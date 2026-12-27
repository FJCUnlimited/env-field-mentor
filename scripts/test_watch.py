"""Observable deterministic tests. No network calls; temporary workspace per test."""
import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs, urlparse

import watch


def epmc(items, total=None, cursor=None):
    return {"hitCount": len(items) if total is None else total, "resultList": {"result": items}, "nextCursorMark": cursor}


def crossref(items, total=None, cursor=None):
    return {"message": {"total-results": len(items) if total is None else total, "items": items, "next-cursor": cursor}}


def paper(n=1):
    return {"source": "MED", "id": str(n), "pmid": str(n), "doi": f"10.1234/item{n}", "title": f"3D printed microfluidic environmental sensor {n}", "firstPublicationDate": "2026-10-01", "firstIndexDate": "2026-10-02", "electronicPublicationDate": "2026-09-29", "journalInfo": {"printPublicationDate": "2026-11-01"}, "abstractText": "<p>Background: A.</p><p>Methods: B.</p><p>Results: C.</p>"}


def config(**overrides):
    cfg = {"sources": ["europepmc"], "queries": [{"id": "test", "label": "微流控", "europepmc": "microfluidic AND environmental", "crossref": "microfluidic environmental"}], "window_days": 30, "overlap_days": 7, "max_candidates": 10, "page_size": 2, "max_pages_per_query": 2, "timeout_seconds": 1}
    cfg.update(overrides)
    return cfg


def fake(epages=None, cpub=None, cindex=None):
    return watch.FixtureFetcher({"streams": {"europepmc/test/publication_or_update": epages or [epmc([])], "crossref/test/publication": cpub or [crossref([])], "crossref/test/indexed": cindex or [crossref([])]}})


TODAY = dt.date(2026, 10, 9)


class WatchTests(unittest.TestCase):
    def test_doi_pmid_cross_source_dedup_and_provenance(self):
        cr = {"DOI": "https://doi.org/10.1234/ITEM1", "title": ["Same paper"], "published-online": {"date-parts": [[2026, 9, 29]]}, "indexed": {"date-time": "2026-10-03T00:00:00Z"}}
        s, r = watch.collect(config(sources=["europepmc", "crossref"]), watch.initial_state(), TODAY, fake([epmc([paper()])], [crossref([cr])]))
        self.assertEqual(len(r["candidates"]), 1)
        self.assertEqual(s["aliases"]["doi:10.1234/item1"], s["aliases"]["pmid:1"])
        p = r["candidates"][0]
        self.assertEqual({x["source"] for x in p["provenance"]}, {"europepmc", "crossref"})
        self.assertTrue(all(x["api_url"].startswith("https://") and x["query"] and x["retrieved_at"] for x in p["provenance"]))
        self.assertFalse(p["full_text_read"])

    def test_rerun_has_no_duplicate_delivery(self):
        s, r = watch.collect(config(), watch.initial_state(), TODAY, fake([epmc([paper()])]))
        s2, r2 = watch.collect(config(), s, TODAY, fake([epmc([paper()])]))
        self.assertEqual(len(r["candidates"]), 1)
        self.assertEqual(r2["candidates"], [])
        self.assertEqual(len(s2["records"]), 1)

    def test_failure_does_not_advance_and_recovers(self):
        s, r = watch.collect(config(), watch.initial_state(), TODAY, fake([{"error": "HTTP 503"}]))
        key = next(iter(s["streams"]))
        self.assertEqual(r["status"], "partial")
        self.assertNotIn("last_complete_to", s["streams"][key])
        self.assertEqual(s["streams"][key]["pending"]["cursor"], "*")
        s2, r2 = watch.collect(config(), s, TODAY, fake([epmc([paper()])]))
        self.assertEqual(r2["status"], "complete")
        self.assertEqual(len(r2["candidates"]), 1)
        self.assertIn("失败，不代表无新文献", watch.render_markdown(r))

    def test_partial_source_preserves_success_and_retry(self):
        cfg = config(sources=["europepmc", "crossref"])
        s, r = watch.collect(cfg, watch.initial_state(), TODAY, fake([epmc([paper()])], [{"error": "timeout"}], [crossref([])]))
        self.assertEqual(len(r["candidates"]), 1)
        self.assertEqual(r["status"], "partial")
        cr = {"DOI": "10.1234/item2", "title": ["Second item"]}
        s2, r2 = watch.collect(cfg, s, TODAY, fake([epmc([paper()])], [crossref([cr])]))
        self.assertEqual(len(r2["candidates"]), 1)
        self.assertEqual(r2["candidates"][0]["doi"], "10.1234/item2")

    def test_all_structured_abstract_sections_and_date_precision(self):
        p = watch.normalize("europepmc", paper(), {"query_id": "x", "query": "x"})
        self.assertIn("Background: A.\nMethods: B.\nResults: C.", p["abstract"])
        self.assertEqual(p["dates"]["published_online"], "2026-09-29")
        self.assertEqual(p["dates"]["published_print"], "2026-11-01")
        self.assertEqual(p["dates"]["indexed"], "2026-10-02")
        self.assertEqual(watch.date_parts({"date-parts": [[2026]]}), "2026")
        self.assertEqual(watch.date_parts({"date-parts": [[2026, 9]]}), "2026-09")
        self.assertIsNone(watch.date_parts({"date-parts": [[None]]}))
        self.assertIsNone(watch.date_parts({"date-parts": [[2026, 13]]}))
        self.assertIsNone(watch.date_parts({"date-parts": [[2026, 2, 30]]}))

    def test_batch_cap_retains_undelivered(self):
        cfg = config(max_candidates=1, page_size=10)
        s, r = watch.collect(cfg, watch.initial_state(), TODAY, fake([epmc([paper(1), paper(2), paper(3)])]))
        self.assertEqual(len(r["candidates"]), 1)
        self.assertEqual(r["pending_candidates"], 2)
        s2, r2 = watch.collect(cfg, s, TODAY, fake())
        self.assertEqual(len(r2["candidates"]), 1)
        self.assertEqual(r2["pending_candidates"], 1)
        self.assertNotEqual(r["candidates"][0]["id"], r2["candidates"][0]["id"])

    def test_pagination_truncation_and_resume(self):
        cfg = config(max_pages_per_query=1)
        s, r = watch.collect(cfg, watch.initial_state(), TODAY, fake([epmc([paper(1), paper(2)], 3, "NEXT")]))
        self.assertEqual(r["source_log"][0]["status"], "truncated")
        fetch = fake([epmc([paper(3)], 3)])
        s2, r2 = watch.collect(cfg, s, TODAY, fetch)
        self.assertEqual(parse_qs(urlparse(fetch.calls[0]).query)["cursorMark"], ["NEXT"])
        self.assertEqual(r2["source_log"][0]["status"], "complete")
        self.assertEqual(len(s2["records"]), 3)

    def test_missing_cursor_retry_does_not_count_page_twice(self):
        cfg = config(max_pages_per_query=1)
        s, r = watch.collect(cfg, watch.initial_state(), TODAY, fake([epmc([paper(1), paper(2)], 4)]))
        key = next(iter(s["streams"]))
        self.assertEqual(s["streams"][key]["pending"]["fetched"], 0)
        self.assertEqual(r["source_log"][0]["status"], "error")
        s2, r2 = watch.collect(cfg, s, TODAY, fake([epmc([paper(1), paper(2)], 4, "NEXT")]))
        self.assertEqual(s2["streams"][key]["pending"]["fetched"], 2)
        self.assertEqual(r2["candidates"], [])

    def test_index_and_publication_lanes_are_separate(self):
        publication, _ = watch.stream_url("crossref", "sensor", "publication", "2026-09-01", "2026-10-09", "*", 10)
        indexed, _ = watch.stream_url("crossref", "sensor", "indexed", "2026-09-01", "2026-10-09", "*", 10)
        self.assertIn("from-pub-date", publication)
        self.assertIn("from-index-date", indexed)
        eurl, query = watch.stream_url("europepmc", "sensor", "publication_or_update", "2026-09-01", "2026-10-09", "*", 10)
        self.assertIn("FIRST_PDATE", query)
        self.assertIn("UPDATE_DATE", query)

    def test_explicit_keyword_screen_is_logged(self):
        cfg = config()
        cfg["queries"][0]["include_groups"] = [["microfluid"], ["pfas"]]
        s, r = watch.collect(cfg, watch.initial_state(), TODAY, fake([epmc([paper()])]))
        self.assertEqual(r["candidates"], [])
        self.assertEqual(len(r["source_log"][0]["pages"][0]["screened_out"]), 1)

    def test_old_failure_does_not_block_today(self):
        cfg = config(max_pages_per_query=2)
        yesterday = TODAY - dt.timedelta(days=1)
        s, _ = watch.collect(cfg, watch.initial_state(), yesterday, fake([{"error": "old outage"}]))
        fetch = fake([epmc([paper(9)]), {"error": "old retry still failing"}])
        s2, r2 = watch.collect(cfg, s, TODAY, fetch)
        self.assertEqual(len(fetch.calls), 2)
        self.assertIn("2026-10-09", parse_qs(urlparse(fetch.calls[0]).query)["query"][0])
        self.assertIn("2026-10-08", parse_qs(urlparse(fetch.calls[1]).query)["query"][0])
        self.assertEqual(r2["candidates"][0]["pmid"], "9")
        self.assertEqual(r2["source_log"][0]["job_kind"], "current_window")
        self.assertEqual(r2["status"], "partial")
        self.assertEqual(len(next(iter(s2["streams"].values()))["backlog"]), 1)

    def test_crossref_relevance_cursor_keeps_date_filter_and_resumes(self):
        cfg = config(sources=["crossref"], max_pages_per_query=1)
        items = [{"DOI": f"10.1234/item{n}", "title": [str(n)]} for n in (1, 2)]
        s, _ = watch.collect(cfg, watch.initial_state(), TODAY, fake(cpub=[crossref(items, 3, "NEXT")]))
        fetch = fake(cpub=[crossref([{"DOI": "10.1234/item3", "title": ["3"]}], 3)])
        _, report = watch.collect(cfg, s, TODAY, fetch)
        params = parse_qs(urlparse(fetch.calls[0]).query)
        self.assertEqual(params["cursor"], ["NEXT"])
        self.assertEqual(params["sort"], ["score"])
        self.assertEqual(params["query.bibliographic"], ["microfluidic environmental"])
        self.assertIn("from-pub-date", params["filter"][0])
        self.assertNotIn("offset", params)
        self.assertEqual(report["status"], "complete")

    def test_timezone_day_boundary(self):
        instant = dt.datetime(2026, 10, 9, 17, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(watch.local_today({"timezone": "Asia/Shanghai"}, instant), dt.date(2026, 10, 10))

    def test_old_reindexed_work_keeps_old_publication_date(self):
        raw = {"DOI": "10.1234/old", "title": ["Old work"], "published": {"date-parts": [[2000, 9]]}, "indexed": {"date-time": "2026-10-01T00:00:00Z"}}
        normalized = watch.normalize("crossref", raw, {"query": "x", "query_id": "x"})
        self.assertEqual(normalized["dates"]["first_publication"], "2000-09")
        self.assertEqual(normalized["dates"]["indexed"], "2026-10-01T00:00:00Z")

    def test_dry_run_no_write_and_fixture_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(json.dumps({"workspace": ".", "watch_config": "watch.json"}), encoding="utf-8")
            (root / "watch.json").write_text(json.dumps(config()), encoding="utf-8")
            before = set(root.iterdir())
            plan = watch.run(root / "config.json", "2026-10-09", dry_run=True)
            self.assertEqual(plan["network_requests"], 0)
            self.assertEqual(set(root.iterdir()), before)
            fixture = root / "fixture.json"
            fixture.write_text(json.dumps({"streams": {"europepmc/test/publication_or_update": [epmc([paper()])]}}), encoding="utf-8")
            out = watch.run(root / "config.json", "2026-10-09", fixture=fixture)
            self.assertIn("fixture", Path(out["state"]).parts)
            self.assertFalse((root / "课题记录/watch-state.json").exists())
            self.assertTrue(Path(out["json"]).exists())
            self.assertTrue(Path(out["markdown"]).exists())

    def test_empty_sources_is_configuration_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(json.dumps({"workspace": ".", "watch_config": "watch.json"}), encoding="utf-8")
            (root / "watch.json").write_text(json.dumps(config(sources=[])), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-empty"):
                watch.run(root / "config.json", "2026-10-09", dry_run=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
