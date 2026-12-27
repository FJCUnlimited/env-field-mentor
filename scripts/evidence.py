"""Read-only comparisons for a local library. No external archive is bundled."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import library

FIELDS = ("analyte", "matrix", "preparation", "detector", "unit", "denominator", "sample_set")
ATTRS = ("title", "doi", "version", "study", "design", "limits", "hypothesis", *FIELDS)
LEVEL = ("indexed", "abstract_screened", "relevant_pages_checked", "full_text_checked")
RELATIONS = ("version", "cites", "same_samples", "complement", "conflict", "method")
IDENT = re.compile(r"LIT-[0-9a-f]{16}\Z")
UNKNOWN = {"", "unknown", "待核", "待核实", "未报告", "未说明", "n/a", "unknown sample"}


def read_note(knowledge, doc):
    ident = doc["id"]
    if not IDENT.fullmatch(ident) or ident != "LIT-" + doc["sha256"][:16]:
        raise ValueError("Unrecognized library identifier")
    path = knowledge / "evidence" / (ident + ".json")
    card = knowledge / "cards" / (ident + ".md")
    for current in (path, card):
        if not current.resolve().is_relative_to(knowledge.resolve()):
            raise ValueError("Evidence paths must stay within the local knowledge directory.")
    data = library.read_json(path, default={})
    if not isinstance(data, dict):
        raise ValueError(f"{ident}: expected an evidence object")
    year = data.get("year")
    if year is not None and (type(year) is not int or not 1000 <= year <= 9999):
        raise ValueError(f"{ident}: year must be a four-digit integer or null")
    level = data.get("level", "indexed")
    if level not in LEVEL:
        raise ValueError(f"{ident}: invalid reading level")
    for key in ATTRS:
        if key in data and not isinstance(data[key], str):
            raise ValueError(f"{ident}: {key} must be text")
    facts, links = data.get("facts", []), data.get("links", [])
    if not isinstance(facts, list) or not isinstance(links, list):
        raise ValueError(f"{ident}: facts and links must be arrays")
    locations = []
    for fact in facts:
        if not isinstance(fact, dict) or not isinstance(fact.get("observation"), str) or not fact["observation"].strip():
            raise ValueError(f"{ident}: provide a factual observation")
        unit = fact.get("unit")
        if type(unit) is not int or not 1 <= unit <= len(doc["segments"]):
            raise ValueError(f"{ident}: fact outside the indexed document")
        seg = doc["segments"][unit - 1]
        anchor = {key: seg.get(key) for key in ("page", "line_start", "line_end", "needs_visual_or_ocr", "error")}
        locations.append({"unit": unit, "observation": fact["observation"], "location": anchor,
                          "label": fact.get("label", ""), "interpretation": fact.get("interpretation", "")})
    if level in LEVEL[2:] and not locations:
        raise ValueError(f"{ident}: record at least one checked source location")
    for link in links:
        if (not isinstance(link, dict) or link.get("type") not in RELATIONS
                or not IDENT.fullmatch(str(link.get("target", ""))) or link["target"] == ident
                or not isinstance(link.get("basis"), str) or not link["basis"].strip()):
            raise ValueError(f"{ident}: specify relation, target and evidence for every link")
    return {"id": ident, "paths": doc["paths"], "sha256": doc["sha256"],
            "card": str(card) if card.is_file() else None, "extraction": doc["extraction_status"],
            "manual_level": level, "year": year, **{k: data.get(k, "").strip() for k in ATTRS},
            "facts": locations, "links": links, "note_file": str(path)}


def compare(notes):
    checks = {}
    for field in FIELDS:
        values = [n[field] for n in notes]
        normalized = [library.normalized(v) for v in values]
        unknown = any(v in UNKNOWN for v in normalized)
        # Units can be case-sensitive. Never equate m and M by normalization.
        if field in ("unit", "sample_set"):
            normalized = values
        status = "unknown" if unknown else "different" if len(set(normalized)) > 1 else "same_label"
        checks[field] = {"status": status, "values": values}
    overlaps = []
    for i, left in enumerate(notes):
        for right in notes[i + 1:]:
            reasons = []
            for name in ("doi", "study", "sample_set"):
                v = library.normalized(left[name])
                u = library.normalized(right[name])
                if name == "doi":
                    v = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", v)
                    u = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", u)
                if v not in UNKNOWN and v == u:
                    reasons.append(name)
            for item, other in ((left, right), (right, left)):
                for rel in item["links"]:
                    if rel["target"] == other["id"] and rel["type"] in ("version", "same_samples"):
                        reasons.append(rel["type"])
            if reasons:
                overlaps.append({"pair": [left["id"], right["id"]], "reasons": sorted(set(reasons))})
    return {"order": [n["id"] for n in notes], "comparability": checks,
            "possible_overlap": overlaps, "records": notes,
            "caution": "核对数据来源、采样批次和统计口径。字段同名不能证明可合并，未检出重叠线索也不能证明样本独立。"}


def query(workspace: Path, source: Path, knowledge: Path, argv):
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_subparsers(dest="operation", required=True)
    for name in ("links", "review"):
        mode.add_parser(name).add_argument("id")
    mode.add_parser("compare").add_argument("ids", nargs="+")
    time = mode.add_parser("timeline")
    time.add_argument("terms", nargs="*")
    args = p.parse_args(argv)
    index = library.require_fresh(source, knowledge)
    active = {i: d for i, d in index["documents"].items() if d["active"]}

    def resolve(i):
        if i not in active:
            raise ValueError(f"No active source for {i}. Run catalog and check the original.")
        return read_note(knowledge, active[i])

    if args.operation == "review":
        item = resolve(args.id)
        item["caution"] = "研读层级与事实由记录者填写。这里只验证编号与位置，需回到原文核图表及上下文。"
        return item
    if args.operation == "compare":
        if len(set(args.ids)) != len(args.ids) or not 2 <= len(args.ids) <= 12:
            raise ValueError("Select two to twelve distinct document IDs.")
        return compare([resolve(k) for k in args.ids])
    if args.operation == "links":
        resolve(args.id)
        results = []
        for i in active:
            for rel in resolve(i)["links"]:
                if i == args.id or rel["target"] == args.id:
                    results.append({"source": i, "target": rel["target"], "type": rel["type"],
                                    "basis": rel["basis"], "target_active": rel["target"] in active})
        return {"id": args.id, "relations": results, "scope": "仅展示手工记录的关系。"}
    result = []
    for i in active:
        note = resolve(i)
        haystack = library.normalized(" ".join([*note["paths"], *(note[k] for k in ATTRS)]))
        if all(library.normalized(t) in haystack for t in args.terms):
            result.append({k: note[k] for k in ("year", "id", "title", "paths", "version", "doi", "manual_level")})
    result.sort(key=lambda r: (r["year"] is None, r["year"] or 0, r["id"]))
    return {"timeline": result, "dated": sum(r["year"] is not None for r in result),
            "scope": "按核对后填写的年份排列。无年份者列在末尾，不根据文件名或 DOI 推定。"}
