"""Portable, offline integration tests for env-field-mentor."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mentor
from library import LibraryError


class LocalProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "work area 中文"
        self.cli("init")
        self.inputs = self.home / "参考文献"
        self.notes = self.home / "知识库" / "evidence"

    def cli(self, *args):
        return mentor.run(["--home", str(self.home), *args])

    def add_pair(self):
        for p in ("a", "b"):
            (self.inputs / (p + ".txt")).write_text("Heading " + p + "\n\nPortable water sensor.", "utf-8")
        self.cli("sync")
        ids = sorted(x["id"] for x in self.cli("catalog")["documents"])
        self.notes.mkdir(parents=True)
        return ids

    def put(self, ident, **content):
        (self.notes / (ident + ".json")).write_text(json.dumps(content), "utf-8")

    def test_demo_is_offline(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")):
            data = mentor.run(["demo"])
            self.assertEqual(data["unique_documents"], 1)
            self.assertEqual((data["line_start"], data["line_end"]), (3, 4))
            self.assertIn("portable", data["matched_terms"])

    def test_init_is_repeatable_and_preserves_files(self):
        prefs = self.home / mentor.CONFIG["watch_config"]
        prefs.write_text('{"saved":"yes"}', "utf-8")
        self.assertEqual(self.cli("init")["created"], [])
        self.assertEqual(json.loads(prefs.read_text("utf-8")), {"saved": "yes"})
        self.assertIn("watch_warning", self.cli("doctor"))

    def test_never_initialize_in_the_checkout(self):
        with self.assertRaises(ValueError):
            mentor.run(["--home", str(mentor.ROOT / "test-private"), "init"])

    def test_preview_is_offline_and_creates_no_reports(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")):
            r = self.cli("watch", "--today", "2025-01-02")
            self.assertEqual(r["network_requests"], 0)
            self.assertEqual(len(r["plan"]), 3)
            self.assertFalse(list((self.home / "文献初筛").iterdir()))
            self.assertFalse(self.cli("doctor")["index_exists"])

    def test_paths_and_freshness(self):
        u, v = self.add_pair()
        self.assertEqual(self.cli("search", "便携")["total_hits"], 2)
        self.assertEqual(self.cli("page", "--doc", u, "--segment", "2")["line_start"], 3)
        self.assertEqual(self.cli("review", v)["manual_level"], "indexed")
        (self.inputs / "a.txt").write_text("Different paper.", "utf-8")
        with self.assertRaisesRegex(LibraryError, "stale"):
            self.cli("review", u)

    def test_no_silent_upgrades_or_invalid_locations(self):
        u, v = self.add_pair()
        self.put(u, level="full_text_checked")
        with self.assertRaises(ValueError):
            self.cli("review", u)
        self.put(u, facts=[{"observation": "value", "unit": 3}])
        with self.assertRaises(ValueError):
            self.cli("review", u)
        self.put(u, facts=[{"observation": "observed", "unit": 2}])
        current = self.cli("review", u)
        self.assertEqual(current["manual_level"], "indexed")
        self.assertEqual(current["facts"][0]["location"]["line_start"], 3)

    def test_overlaps_and_unit_case_sensitivity(self):
        u, v = self.add_pair()
        self.put(u, unit="mM", matrix="water", year=2014, doi="https://doi.org/10.0000/demo",
                 links=[{"type": "same_samples", "target": v, "basis": "Synthetic example"}])
        self.put(v, unit="mm", matrix="water", title="example", doi="10.0000/DEMO")
        result = self.cli("compare", u, v)
        self.assertEqual(result["comparability"]["unit"]["status"], "different")
        self.assertEqual(result["comparability"]["matrix"]["status"], "same_label")
        self.assertEqual(result["comparability"]["denominator"]["status"], "unknown")
        self.assertEqual(result["possible_overlap"][0]["reasons"], ["doi", "same_samples"])
        self.assertEqual(self.cli("links", v)["relations"][0]["source"], u)
        self.assertEqual(self.cli("timeline")["timeline"][-1]["id"], v)
        self.assertEqual(self.cli("timeline", "example")["timeline"][0]["id"], v)

    def test_relationship_to_missing_item_is_marked(self):
        u, v = self.add_pair()
        self.put(u, links=[{"target": v, "type": "method", "basis": "related method"}])
        path = self.inputs / self.cli("review", v)["paths"][0]
        path.unlink()
        self.cli("sync")
        self.assertFalse(self.cli("links", u)["relations"][0]["target_active"])
        with self.assertRaises(ValueError):
            self.cli("compare", u, v)

    def test_missing_home_and_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "No configuration"):
            mentor.run(["--home", str(self.home / "missing"), "status"])
        u, _ = self.add_pair()
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.cli("compare", u, u)

    def test_explicit_config(self):
        args = ["--config", str(self.home / mentor.NAME)]
        self.assertTrue(mentor.run(args + ["doctor"])["library_exists"])
        self.assertEqual(mentor.run(args + ["sync"])["unique_documents"], 0)
        with self.assertRaises(ValueError):
            mentor.run(args + ["init"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
