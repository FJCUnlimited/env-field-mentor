#!/usr/bin/env python3
"""Bounded, resumable metadata/abstract literature watch. Python standard library only."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request
import uuid

UTC = dt.timezone.utc
ENDPOINTS = {
    "europepmc": "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
    "crossref": "https://api.crossref.org/works",
}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def text_only(value):
    """Keep all abstract sections, remove markup without executing anything."""
    if not value:
        return ""
    value = str(value)
    # Separators preserve boundaries of JATS/HTML sections, including labeled abstracts.
    value = re.sub(r"</(?:p|sec|title|jats:p|jats:sec|jats:title)>", "\n", value, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def doi_normalize(value):
    value = str(value or "").strip()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value, flags=re.I)
    return value.lower().strip()


def date_parts(value):
    parts = (value or {}).get("date-parts", [[]])[0]
    # Keep source precision: year-only is not silently January 1.
    if not parts or any(type(n) is not int for n in parts) or not 1 <= len(parts) <= 3:
        return None
    if not 1 <= parts[0] <= 9999 or (len(parts) >= 2 and not 1 <= parts[1] <= 12):
        return None
    if len(parts) == 3:
        try:
            dt.date(*parts)
        except ValueError:
            return None
    return "-".join(str(n).zfill(4 if i == 0 else 2) for i, n in enumerate(parts)) or None


def aliases(record):
    found = []
    if record.get("doi"):
        found.append("doi:" + doi_normalize(record["doi"]))
    if record.get("pmid"):
        found.append("pmid:" + str(record["pmid"]))
    if record.get("pmcid"):
        found.append("pmcid:" + str(record["pmcid"]).upper())
    if not found:
        # Source ID is safer than merging different works with similar titles.
        found.append(record["source_key"])
    return found


def normalize(source, raw, provenance):
    if source == "europepmc":
        if not raw.get("id"):
            raise ValueError("Europe PMC item lacks stable source id")
        journal = raw.get("journalInfo") or {}
        record = {
            "title": text_only(raw.get("title", "")), "doi": doi_normalize(raw.get("doi")),
            "pmid": raw.get("pmid") or (raw.get("id") if raw.get("source") == "MED" else None),
            "pmcid": raw.get("pmcid"), "authors": raw.get("authorString", ""),
            "journal": (journal.get("journal") or {}).get("title", ""),
            "abstract": text_only(raw.get("abstractText")),
            "publication_type": (raw.get("pubTypeList") or {}).get("pubType", []),
            "dates": {
                "published_online": raw.get("electronicPublicationDate"),
                "published_print": journal.get("printPublicationDate"),
                "first_publication": raw.get("firstPublicationDate"),
                "indexed": raw.get("firstIndexDate"),
                "updated": raw.get("dateOfRevision"),
            },
            "source_key": "europepmc:" + str(raw.get("source", "")) + ":" + str(raw.get("id", "")),
            "source_url": "https://europepmc.org/article/" + str(raw.get("source", "MED")) + "/" + str(raw.get("id", "")),
        }
    else:
        if not raw.get("DOI"):
            raise ValueError("Crossref item lacks DOI")
        record = {
            "title": text_only("; ".join(raw.get("title", []))), "doi": doi_normalize(raw.get("DOI")),
            "pmid": None, "pmcid": None,
            "authors": "; ".join(" ".join(filter(None, [x.get("given"), x.get("family")])) or x.get("name", "") for x in raw.get("author", [])),
            "journal": "; ".join(raw.get("container-title", [])),
            "abstract": text_only(raw.get("abstract")), "publication_type": [raw.get("type", "unknown")],
            "dates": {
                "published_online": date_parts(raw.get("published-online")),
                "published_print": date_parts(raw.get("published-print")),
                "first_publication": date_parts(raw.get("published") or raw.get("issued")),
                "indexed": (raw.get("indexed") or {}).get("date-time"),
                "updated": (raw.get("deposited") or {}).get("date-time"),
            },
            "source_key": "crossref:" + doi_normalize(raw.get("DOI")),
            "source_url": raw.get("URL", ""),
        }
    record["evidence_level"] = "abstract_only" if record["abstract"] else "metadata_only"
    record["full_text_read"] = False
    record["provenance"] = [dict(provenance, source=source, record_url=record["source_url"], source_dates=copy.deepcopy(record["dates"]))]
    record["id"] = aliases(record)[0]
    return record


def merge_record(old, new):
    for key in ("doi", "pmid", "pmcid", "title", "authors", "journal"):
        if not old.get(key) and new.get(key):
            old[key] = new[key]
    if len(new.get("abstract", "")) > len(old.get("abstract", "")):
        old["abstract"] = new["abstract"]
        old["evidence_level"] = new["evidence_level"]
    for key, value in new.get("dates", {}).items():
        if not old["dates"].get(key):
            old["dates"][key] = value
    for p in new.get("provenance", []):
        signature = (p["source"], p["query_id"], p["query"], p["record_url"])
        if not any((q["source"], q["query_id"], q["query"], q["record_url"]) == signature for q in old["provenance"]):
            old["provenance"].append(p)
    return old


def add_record(state, record):
    ids = aliases(record)
    matched = {state["aliases"][key] for key in ids if key in state["aliases"]}
    canonical = sorted(matched)[0] if matched else record["id"]
    if canonical not in state["records"]:
        state["records"][canonical] = record
    else:
        merge_record(state["records"][canonical], record)
    # A later bridge record may connect DOI-only and PMID-only entries.
    for other in matched - {canonical}:
        merge_record(state["records"][canonical], state["records"].pop(other))
        if other in state["delivered"] and canonical not in state["delivered"]:
            state["delivered"].append(canonical)
        for key, target in list(state["aliases"].items()):
            if target == other:
                state["aliases"][key] = canonical
    state["records"][canonical]["id"] = canonical
    for key in ids:
        state["aliases"][key] = canonical


def load_config(path):
    path = Path(path).resolve()
    main = read_json(path)
    workspace = Path(main["workspace"])
    if not workspace.is_absolute():
        workspace = (path.parent / workspace).resolve()
    watch = read_json(workspace / main.get("watch_config", "跟踪配置.json"))
    for key, default in {"window_days": 30, "overlap_days": 7, "max_candidates": 20, "page_size": 25, "max_pages_per_query": 2, "timeout_seconds": 20}.items():
        watch.setdefault(key, default)
        if not isinstance(watch[key], int) or watch[key] <= 0:
            raise ValueError(f"{key} must be a positive integer")
    watch.setdefault("sources", ["europepmc", "crossref"])
    if not isinstance(watch["sources"], list) or not watch["sources"]:
        raise ValueError("sources must be a non-empty list; an empty watch is not a successful search")
    if not watch.get("queries"):
        raise ValueError("queries must contain at least one search")
    if any(x not in ENDPOINTS for x in watch["sources"]):
        raise ValueError("Supported sources: europepmc, crossref")
    if len({q["id"] for q in watch["queries"]}) != len(watch["queries"]):
        raise ValueError("query ids must be unique")
    for query in watch["queries"]:
        for source in watch["sources"]:
            if not query.get(source):
                raise ValueError(f"Missing {source} query for {query['id']}")
    return main, watch, workspace


def initial_state():
    return {"version": 1, "records": {}, "aliases": {}, "delivered": [], "streams": {}}


def make_streams(watch):
    for query in watch["queries"]:
        for source in watch["sources"]:
            for lane in (["publication_or_update"] if source == "europepmc" else ["publication", "indexed"]):
                digest = hashlib.sha256(json.dumps(["bibliographic-score-v2", query[source], query.get("include_groups", [])], sort_keys=True).encode()).hexdigest()[:12]
                yield f"{source}/{query['id']}/{lane}/{digest}", source, query, lane


def stream_url(source, query, lane, start, end, cursor, page_size, mailto=None):
    if source == "europepmc":
        effective = f"({query}) AND (FIRST_PDATE:[{start} TO {end}] OR UPDATE_DATE:[{start} TO {end}])"
        params = {"query": effective, "resultType": "core", "format": "json", "pageSize": min(page_size, 1000), "cursorMark": cursor}
    else:
        field = "pub" if lane == "publication" else "index"
        # Date filters bound recency; relevance sorting prevents a small daily
        # page budget from being spent on unrelated recently indexed records.
        # Score sorting supports cursors (published sorting does not).
        params = {"query.bibliographic": query, "filter": f"from-{field}-date:{start},until-{field}-date:{end}", "rows": min(page_size, 1000), "sort": "score", "order": "desc", "cursor": cursor}
        if mailto:
            params["mailto"] = mailto
        effective = query
    return ENDPOINTS[source] + "?" + urllib.parse.urlencode(params), effective


def http_fetch(source, query_id, lane, url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": "env-field-mentor/0.1 (local research metadata watch)", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


class FixtureFetcher:
    """Fixture JSON: {streams: {'source/query_id/lane': [payload or {error:...}, ...]}}."""
    def __init__(self, fixture):
        self.data = copy.deepcopy(fixture["streams"])
        self.calls = []

    def __call__(self, source, query_id, lane, url, timeout):
        key = f"{source}/{query_id}/{lane}"
        self.calls.append(url)
        entries = self.data.get(key, [])
        if not entries:
            raise RuntimeError("Missing fixture response for " + key)
        value = entries.pop(0)
        if "error" in value:
            raise RuntimeError(value["error"])
        return value


def collect_job(watch, state, key, source, query, lane, job, page_budget, now, fetch):
    entry = {"stream": key, "source": source, "query_id": query["id"], "lane": lane, "from": job["from"], "to": job["to"], "pages": [], "status": "truncated"}
    for _ in range(page_budget):
        url, effective = stream_url(source, query[source], lane, job["from"], job["to"], job["cursor"], watch["page_size"], watch.get("mailto"))
        page_log = {"url": url, "cursor": job["cursor"], "retrieved_at": now}
        entry["pages"].append(page_log)
        try:
            data = fetch(source, query["id"], lane, url, watch["timeout_seconds"])
            if source == "europepmc":
                if "resultList" not in data or "hitCount" not in data:
                    raise ValueError("Europe PMC response lacks resultList/hitCount")
                items = data["resultList"].get("result", [])
                total, next_cursor = int(data["hitCount"]), data.get("nextCursorMark")
            else:
                message = data.get("message", {})
                if "items" not in message or "total-results" not in message:
                    raise ValueError("Crossref response lacks items/total-results")
                items = message["items"]
                total, next_cursor = int(message["total-results"]), message.get("next-cursor")
            page_log.update({"count": len(items), "total_reported": total})
            # Normalize whole page first; failure leaves the cursor unchanged.
            batch = [normalize(source, raw, {"query_id": query["id"], "query_label": query.get("label", query["id"]), "query": effective, "api_url": url, "retrieved_at": now, "date_lane": lane}) for raw in items]
            page_log["screened_out"] = []
            for record in batch:
                content = (record["title"] + " " + record["abstract"]).casefold()
                groups = query.get("include_groups", [])
                if groups and not all(any(term.casefold() in content for term in group) for group in groups):
                    page_log["screened_out"].append({"id": record["id"], "title": record["title"], "reason": "title/abstract include_groups not matched; may be a false negative"})
                else:
                    add_record(state, record)
            fetched_after = job["fetched"] + len(items)
            complete = not items or fetched_after >= total or len(items) < min(watch["page_size"], 1000)
            if complete:
                entry["status"] = "complete"
                break
            if not next_cursor or (source == "europepmc" and next_cursor == job["cursor"]):
                raise ValueError("Incomplete page has no advancing cursor; needs retry")
            job["cursor"] = next_cursor
            job["fetched"] = fetched_after
        except Exception as exc:
            page_log["error"] = f"{type(exc).__name__}: {exc}"
            entry["status"] = "error"
            break
    return entry


def collect(watch, state, today, fetch=http_fetch):
    """Latest-day checking stays active while incomplete older windows remain queued."""
    state = copy.deepcopy(state)
    log = []
    now = dt.datetime.now(UTC).isoformat()
    for key, source, query, lane in make_streams(watch):
        checkpoint = state["streams"].setdefault(key, {})
        backlog = checkpoint.setdefault("backlog", [])
        job = checkpoint.get("pending")
        if job and job["to"] < today.isoformat():
            backlog.append(job)
            job = None
        if not job:
            start = today - dt.timedelta(days=watch["window_days"] - 1)
            if checkpoint.get("last_complete_to") and not backlog:
                start = min(start, dt.date.fromisoformat(checkpoint["last_complete_to"]) - dt.timedelta(days=watch["overlap_days"]))
            if backlog:
                # The newest saved window ends at least here; overlap bridges long outages.
                most_recent = max(dt.date.fromisoformat(j["to"]) for j in backlog)
                start = min(start, most_recent - dt.timedelta(days=watch["overlap_days"]))
            job = {"from": start.isoformat(), "to": today.isoformat(), "cursor": "*", "fetched": 0}
        checkpoint["pending"] = job
        budget = watch["max_pages_per_query"]
        # Reserve one page for the oldest backlog when budget allows. A fresh day's
        # first page is always attempted, even if yesterday's source failed.
        head_budget = 1 if backlog else budget
        entry = collect_job(watch, state, key, source, query, lane, job, head_budget, now, fetch)
        entry["job_kind"] = "current_window"
        log.append(entry)
        budget -= len(entry["pages"])
        if entry["status"] == "complete":
            checkpoint["last_complete_to"] = max(checkpoint.get("last_complete_to", ""), job["to"])
            checkpoint.pop("pending", None)
        if backlog and budget > 0:
            older = backlog[0]
            older_entry = collect_job(watch, state, key, source, query, lane, older, budget, now, fetch)
            older_entry["job_kind"] = "older_backlog"
            log.append(older_entry)
            if older_entry["status"] == "complete":
                checkpoint["last_complete_to"] = max(checkpoint.get("last_complete_to", ""), older["to"])
                backlog.pop(0)
        entry["remaining_backlog_windows"] = len(backlog)
        if backlog and not any(e["stream"] == key and e["status"] != "complete" for e in log):
            log.append({"stream": key, "source": source, "query_id": query["id"], "lane": lane, "from": backlog[0]["from"], "to": backlog[-1]["to"], "pages": [], "status": "backlog", "remaining_backlog_windows": len(backlog)})
    delivered = set(state["delivered"])
    pending = [r for key, r in state["records"].items() if key not in delivered]
    # Newest first publication is only display order; index date is not publication date.
    pending.sort(key=lambda r: (r["dates"].get("first_publication") or "", r["title"]), reverse=True)
    selected = pending[:watch["max_candidates"]]
    for record in selected:
        state["delivered"].append(record["id"])
    return state, {"schema_version": 1, "generated_at": now, "as_of": today.isoformat(), "evidence_scope": "API metadata and available abstracts only; no full text read; no scientific conclusions generated", "status": "partial" if any(e["status"] != "complete" for e in log) else "complete", "candidates": selected, "pending_candidates": len(pending) - len(selected), "source_log": log}


def render_markdown(report):
    lines = [f"# 文献初筛清单 · {report['as_of']}", "", "> 本清单是 API 题录及可获得摘要的候选筛选；尚未精读全文、验证性能数据或形成科研结论。来源更新时间不是发表时间。", "", f"运行状态：{report['status']}；本批新候选 {len(report['candidates'])} 篇；未送达候选 {report['pending_candidates']} 篇。", "", "## 检索覆盖与异常", ""]
    for entry in report["source_log"]:
        lines.append(f"- {entry['source']} / {entry['query_id']} / {entry['lane']}：{entry['from']}—{entry['to']}；{entry['status']}；{len(entry['pages'])} 页。")
        for page in entry["pages"]:
            lines.append(f"  - [API 检索记录]({page['url']})；返回 {page.get('count', '未知')} / 总数 {page.get('total_reported', '未知')}；标题/摘要词组初筛排除 {len(page.get('screened_out', []))} 篇；读取时间 {page['retrieved_at']}。")
            if page.get("error"):
                lines.append("  - **失败，不代表无新文献：** " + page["error"].replace("\n", " "))
    if any(e["status"] == "truncated" for e in report["source_log"]):
        lines += ["", "**存在分页截断。** 已保存原始时间窗口和下一页游标，后续运行继续；本批不能称为完整覆盖。若游标失效，需按说明保留历史并重置相应 pending 游标。"]
    lines += ["", "## 候选文献", ""]
    if not report["candidates"]:
        lines.append("本批没有新的未送达候选；这不等于领域没有新论文，请结合上方来源状态判断。")
    for i, r in enumerate(report["candidates"], 1):
        url = "https://doi.org/" + r["doi"] if r.get("doi") else r["source_url"]
        lines += [f"### {i}. {r['title']}", "", f"- 原文入口：[论文]({url})；DOI：{r.get('doi') or '未提供'}；PMID：{r.get('pmid') or '未提供'}。", f"- 期刊 / 来源：{r['journal'] or '未提供'}；类型：{', '.join(r['publication_type']) or '未提供'}。", f"- 证据：{r['evidence_level']}；全文已读：否。", "- 日期：" + "；".join(k + "=" + str(v or "未提供") for k, v in r["dates"].items()), "- 匹配检索组：" + "、".join(dict.fromkeys(p["query_label"] for p in r["provenance"])), "", "**来源摘要（如有，未经全文核验）**", "", r["abstract"] or "该接口未提供摘要，不能据此判断实验设计或性能。", "", "**后续研读任务**：判断与目标污染物、实际样品、3D 打印材料/结构、前处理及读出设备的关系；获取全文和 SI 后再提炼可验证的启发。", ""]
    return "\n".join(lines) + "\n"


def local_today(watch, instant=None):
    instant = instant or dt.datetime.now(UTC)
    name = watch.get("timezone", "Asia/Shanghai")
    # Windows Python may not ship IANA tzdata; Shanghai has fixed UTC+08:00
    # for the contemporary dates used by this watch.
    if name == "Asia/Shanghai":
        zone = dt.timezone(dt.timedelta(hours=8))
    else:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(name)
    return instant.astimezone(zone).date()


def run(config, today=None, dry_run=False, fixture=None, output_dir=None):
    main, watch, workspace = load_config(config)
    today = dt.date.fromisoformat(today) if today else local_today(watch)
    state_path = workspace / watch.get("state_file", "课题记录/watch-state.json")
    reports = Path(output_dir) if output_dir else workspace / main.get("reports_dir", "文献日报")
    if not reports.is_absolute():
        reports = workspace / reports
    if dry_run:
        state = read_json(state_path) if state_path.exists() else initial_state()
        plan = []
        for key, source, query, lane in make_streams(watch):
            job = state["streams"].get(key, {}).get("pending", {})
            start = job.get("from", (today - dt.timedelta(days=watch["window_days"] - 1)).isoformat())
            url, _ = stream_url(source, query[source], lane, start, job.get("to", today.isoformat()), job.get("cursor", "*"), watch["page_size"], watch.get("mailto"))
            plan.append({"stream": key, "url": url})
        return {"dry_run": True, "network_requests": 0, "state_written": False, "max_requests": len(plan) * watch["max_pages_per_query"], "plan": plan}
    # Fixture replay always uses an isolated state, never production delivery history.
    if fixture:
        reports = reports / "fixture"
        state_path = reports / "watch-state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    try:
        handle = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError(f"Watch lock exists: {lock_path}. Check for a running process before removing stale lock.") from exc
    try:
        os.write(handle, str(os.getpid()).encode())
        os.close(handle)
        state = read_json(state_path) if state_path.exists() else initial_state()
        if state.get("version") != 1:
            raise ValueError("Unsupported state version; preserve state for migration")
        fetch = FixtureFetcher(read_json(fixture)) if fixture else http_fetch
        updated, report = collect(watch, state, today, fetch)
        report["fixture"] = bool(fixture)
        reports.mkdir(parents=True, exist_ok=True)
        run_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
        prefix = reports / ("文献初筛-" + run_id)
        atomic_json(prefix.with_suffix(".json"), report)
        prefix.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
        # Commit delivery state only after both deliverables exist.
        atomic_json(state_path, updated)
        return {"status": report["status"], "new_candidates": len(report["candidates"]), "pending_candidates": report["pending_candidates"], "json": str(prefix.with_suffix(".json")), "markdown": str(prefix.with_suffix(".md")), "state": str(state_path), "fixture": bool(fixture)}
    finally:
        lock_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--today", help="Local calendar end date YYYY-MM-DD")
    parser.add_argument("--dry-run", action="store_true", help="Print plan only, no HTTP or writes")
    parser.add_argument("--fixture", help="JSON replay; automatically isolates report/state in fixture subfolder")
    parser.add_argument("--output-dir")
    args = parser.parse_args()
    try:
        result = run(args.config, args.today, args.dry_run, args.fixture, args.output_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get("status") == "partial" else 0
    except Exception as exc:
        print(f"watch failed; no successful coverage claimed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
