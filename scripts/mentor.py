"""Local environmental research projects. Python 3.10+. Only watch --fetch uses the Internet."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile

import library
import watch

ROOT = Path(__file__).resolve().parents[1]
NAME = "env-field-mentor.json"
CONFIG = {
    "workspace": ".",
    "library_dir": "参考文献",
    "knowledge_dir": "知识库",
    "reports_dir": "文献初筛",
    "watch_config": "跟踪配置.json",
}
TOPICS = {
    "window_days": 14,
    "overlap_days": 3,
    "page_size": 20,
    "max_pages_per_query": 2,
    "timeout_seconds": 20,
    "max_candidates": 15,
    "sources": ["europepmc", "crossref"],
    "queries": [
        {
            "id": "field-water",
            "label": "水样现场检测",
            "europepmc": 'TITLE_ABS:("water quality" AND ("field analysis" OR "portable sensor"))',
            "crossref": "field analysis portable sensor water quality",
            "include_groups": [["water", "aqueous"], ["field", "portable", "on-site"]],
        }
    ],
}
LIBRARY = ("status", "sync", "catalog", "search", "page")
EVIDENCE = ("review", "compare", "links", "timeline")


def save_new(path, obj):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Expected a regular settings file at {path}")
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(obj, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except FileExistsError:
        return False
    return True


def check_home(path):
    home = path.expanduser().resolve()
    if home.is_relative_to(ROOT):
        raise ValueError("Keep private material outside the skill checkout. Choose another --home.")
    if home == home.parent:
        raise ValueError("Choose a dedicated project directory.")
    return home


def initialize(home):
    """Create missing defaults once. Never rewrite the researcher's settings."""
    home = check_home(home)
    path = home / NAME
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("A regular settings file is required.")
    home.mkdir(parents=True, exist_ok=True)
    created = []
    if not path.exists():
        for key in ("library_dir", "knowledge_dir", "reports_dir"):
            child = home / CONFIG[key]
            if child.is_symlink() or not child.resolve().is_relative_to(home):
                raise ValueError("Workspace directories must stay in the selected folder.")
            if not child.exists():
                child.mkdir()
                created.append(child.name)
            elif not child.is_dir():
                raise ValueError(f"Expected a directory at {child}")
        if save_new(home / CONFIG["watch_config"], TOPICS):
            created.append(CONFIG["watch_config"])
        if save_new(path, CONFIG):
            created.append(NAME)
    return {"workspace": str(home), "config": str(path), "created": created,
            "note": "Existing settings are preserved. Run doctor to inspect the workspace."}


def default_home(args):
    return check_home(Path(args.home or os.environ.get("ENV_FIELD_MENTOR_HOME")
                           or Path.home() / ".env-field-mentor"))


def settings(args):
    if args.config:
        config = Path(args.config).expanduser().resolve()
    elif args.home or os.environ.get("ENV_FIELD_MENTOR_HOME"):
        config = default_home(args) / NAME
    elif (ROOT / "config.json").is_file():
        config = ROOT / "config.json"
    else:
        config = default_home(args) / NAME
    if not config.is_file():
        raise ValueError("No configuration found. Run init or pass --config.")
    workspace, source, knowledge = library.locations(argparse.Namespace(config=str(config), workspace=None))
    for folder in (workspace, source, knowledge):
        check_home(folder)
    if not source.is_relative_to(workspace) or not knowledge.is_relative_to(workspace):
        raise ValueError("Keep sources and derived data in the configured workspace.")
    return config, workspace, source, knowledge


def doctor(config, workspace, source, knowledge):
    result = {"config": str(config), "workspace": str(workspace), "library": str(source),
              "library_exists": source.is_dir(), "index_exists": (knowledge / "index.json").is_file(),
              "pdf_extractors": [name for name in ("pypdf", "pymupdf", "fitz")
                                 if importlib.util.find_spec(name) is not None],
              "python": sys.version.split()[0], "network_requests": 0}
    try:
        _, prefs, _ = watch.load_config(config)
        result.update(watch_queries=len(prefs["queries"]), sources=prefs["sources"])
    except (ValueError, OSError, TypeError, KeyError) as exc:
        result.update(watch_warning=str(exc))
    return result


def demo():
    """An offline example. Only synthetic text is used."""
    with tempfile.TemporaryDirectory(prefix="field-mentor-") as tmp:
        source, dst = Path(tmp) / "inputs", Path(tmp) / "index"
        source.mkdir()
        content = ("教学用虚构样品，不能作为文献证据。\n\n"
                   "A portable microfluidic device was tested with water.\n"
                   "示例记录只说明读出信号发生变化，未测量两相质量回收。\n")
        for name in ["example.md", "same-bytes.txt"]:
            (source / name).write_text(content, encoding="utf-8")
        summary = library.sync_library(source, dst)
        index = library.require_fresh(source, dst)
        hit = library.search_library(index, "微流控 便携", require_all=True)["results"][0]
        unit = library.get_page(index, hit["id"], segment_number=hit["segment"])
        return {"demo": True, "network_requests": 0, "source_files": summary["source_files"],
                "unique_documents": summary["unique_documents"], "reading_status": "indexed",
                "matched_terms": hit["matched_terms"], "line_start": unit["line_start"],
                "line_end": unit["line_end"], "text": unit["text"],
                "next_check": "检查空白、回收和基质响应，再判断信号为什么变化。"}


def screen(config, workspace, args):
    main, pref, _ = watch.load_config(config)
    for name in (main.get("reports_dir", "文献日报"), pref.get("state_file", "课题记录/watch-state.json")):
        path = (workspace / name).resolve()
        if not path.is_relative_to(workspace) or path.is_relative_to(ROOT):
            raise ValueError("Keep screening output in the research workspace.")
    return watch.run(config, today=args.today, dry_run=not args.fetch)


def parser():
    root = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    loc = root.add_mutually_exclusive_group()
    loc.add_argument("--home", help="Project directory, default ~/.env-field-mentor or ENV_FIELD_MENTOR_HOME")
    loc.add_argument("--config", help="Existing project settings file")
    sub = root.add_subparsers(dest="action", required=True)
    sub.add_parser("init", help="Create a separate project without overwriting settings")
    sub.add_parser("demo", help="Run the isolated offline demo")
    sub.add_parser("doctor", help="Inspect configuration without changing it")
    w = sub.add_parser("watch", help="Preview metadata queries. Add --fetch to run them.")
    w.add_argument("--today", help="End date YYYY-MM-DD")
    w.add_argument("--fetch", action="store_true")
    return root


def run(argv):
    lead = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    loc = lead.add_mutually_exclusive_group()
    loc.add_argument("--home")
    loc.add_argument("--config")
    lead.add_argument("command", nargs="?")
    lead.add_argument("tail", nargs=argparse.REMAINDER)
    if not argv or argv[0] in ("-h", "--help"):
        parser().print_help()
        print("Library commands:", ", ".join(LIBRARY), "(see library.py --help)")
        print("Evidence commands:", ", ".join(EVIDENCE), "(see references/cross-reading.md)")
        return None
    opts = lead.parse_args(argv)
    if opts.command in LIBRARY:
        config, *_ = settings(opts)
        args = library.parser().parse_args(["--config", str(config), opts.command, *opts.tail])
        return library.run(args)
    if opts.command in EVIDENCE:
        from evidence import query
        _, workspace, source, knowledge = settings(opts)
        return query(workspace, source, knowledge, [opts.command, *opts.tail])
    args = parser().parse_args(argv)
    if args.action == "demo":
        return demo()
    if args.action == "init":
        if args.config:
            raise ValueError("Use --home for initialization. --config selects an existing project.")
        if not (args.home or os.environ.get("ENV_FIELD_MENTOR_HOME")) and (ROOT / "config.json").exists():
            raise ValueError("A local project is configured. Use doctor, or specify --home for a separate one.")
        return initialize(default_home(args))
    config, workspace, source, knowledge = settings(args)
    if args.action == "doctor":
        return doctor(config, workspace, source, knowledge)
    return screen(config, workspace, args)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        result = run(sys.argv[1:])
        if result is None:
            return 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get("status") == "partial" or result.get("failures") else 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, library.LibraryError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
