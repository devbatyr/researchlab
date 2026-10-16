#!/usr/bin/env python3
"""Metrics of the writer context of a run (wave 2, PW-0.3): composition by tier, type and version; duplicates; budget.

Input: a run folder (outputs/YYYY-MM-DD/HH-MM_<topic>_<run_id>/ with trace.json and report.md), a trace.json, or a wave 0
context file evals/contexts/<run_id>.json. The profile comes from the run metadata (report.md frontmatter / json field),
or --profile. Offline, no network: the search is live, so composition can only be measured on saved traces.

  scripts/context_metrics.py outputs/2026-10-16/15-52_..._h7az3u6r            # JSON
  scripts/context_metrics.py --table RUN1 RUN2 ...                             # markdown table, one row per run
  scripts/context_metrics.py --table --by-topic RUN1 RUN2 ...                  # + mean per topic (E1..E6)
  scripts/context_metrics.py --lists RUN1 RUN2 ...                             # mailing-list / forum / stale URLs per topic
  scripts/context_metrics.py --pair RUN_A RUN_B                                # first 10 sources of two runs

What is a chunk: `content.context` holds the text the writer gets, as a list; each element is one LLM call context (research
report: one element; detailed report: the main context first, then one per subtopic, in the order of the trace - the subtopic
names are not in the trace). A chunk starts with a header line `Source: <url>` (wave 0-1 trace) or `[n] Source: <url> | Tier: ..` (core 0.3.15, a URL's chunks
under one header, split again at their `Title:` lines) followed by `Title:`. n = the number in the header, else `content.source_map`, else the order of the first appearance of
the URL in the run. A paragraph is a line of >= 40 characters; it is a duplicate when its normalised text (lower case,
collapsed spaces) already occurred earlier in the same context. The last chunk is "cut by the budget" when the context is
as long as the budget (the old patch 7a slices the string, so a context at the budget ends mid-chunk).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "telegram_bot", Path("/app")):
    if (_p / "app").is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.domain.profiles import get_profile  # noqa: E402

from app.domain.context_analysis import (  # noqa: E402,F401
    DEFAULT_BUDGET, MIN_PARAGRAPH, TIERS, TYPES, analyze_context, analyze_contexts, parse_chunks, summarize,
)


def _load(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """(meta, content) of a run folder, a trace.json or a wave 0 context json."""
    path = Path(path)
    if path.is_dir():
        trace, report = path / "trace.json", path / "report.md"
    elif path.name == "trace.json":
        trace, report = path, path.with_name("report.md")
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = {k: data.get(k) for k in ("run_id", "topic", "profile", "tone", "report_type")}
        return meta, {"context": data.get("context") or [], "source_map": {}}
    content = json.loads(trace.read_text(encoding="utf-8")).get("content") or {}
    meta: dict[str, Any] = {"run_id": path.name.rsplit("_", 1)[-1] if path.is_dir() else trace.parent.name.rsplit("_", 1)[-1]}
    if report.exists():
        fm = re.match(r"^---\n(.*?)\n---\n", report.read_text(encoding="utf-8"), re.S)
        for key in ("query", "profile", "tone", "report_type"):
            m = re.search(rf'(?m)^{key}:\s*"?(.*?)"?\s*$', fm.group(1)) if fm else None
            if m:
                meta["topic" if key == "query" else key] = m.group(1)
    return meta, content


def subqueries_of(path: Path) -> list[str]:
    """Subqueries of the run from the events of trace.json (empty for files without events)."""
    path = Path(path)
    trace = path / "trace.json" if path.is_dir() else path
    if trace.name != "trace.json" or not trace.exists():
        return []
    for ev in json.loads(trace.read_text(encoding="utf-8")).get("events", []):
        out = str((ev.get("data") or {}).get("output", ""))
        if "I will conduct my research based on the following queries:" in out:
            m = re.search(r"queries:\s*(\[.*\])", out, re.S)
            if m:
                try:
                    import ast

                    return [q for q in ast.literal_eval(m.group(1)) if isinstance(q, str)]
                except (ValueError, SyntaxError):
                    return []
    return []


# ---- metrics ---------------------------------------------------------------------------------------------------------------


def analyze_run(path: Path, profile_id: Optional[str] = None, budget: int = DEFAULT_BUDGET) -> dict[str, Any]:
    meta, content = _load(Path(path))
    pid = profile_id or meta.get("profile") or "systems"
    profile = get_profile(pid)
    ctx = content.get("context") or []
    contexts = [ctx] if isinstance(ctx, str) else list(ctx)
    source_map = content.get("source_map") or {}
    registry: dict[str, int] = {}
    per_context = [analyze_context(c, profile, registry, source_map, budget) for c in contexts]
    run: dict[str, Any] = {"meta": {**meta, "profile": pid}, "contexts": per_context, "n_contexts": len(per_context),
                           "subtopic_contexts": ("per element of content.context, in trace order" if len(per_context) > 1
                                                 else "single context (no subtopic contexts in the trace)")}
    run["summary"] = summarize(per_context)
    run["context_stats"] = content.get("context_stats")  # what the core cut (core 0.3.15+), absent in older traces
    run["dropped_old_versions"] = content.get("dropped_old_versions") or []
    return run


def compare_pair(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """First 10 sources of two runs (the first context of each): as a set and in order."""
    fa, fb = a["summary"]["first10"], b["summary"]["first10"]
    prefix = 0
    for x, y in zip(fa, fb):
        if x != y:
            break
        prefix += 1
    return {"first10_common": len(set(fa) & set(fb)), "first10_total": max(len(fa), len(fb)),
            "same_order_prefix": prefix, "identical": fa == fb}


# ---- markdown --------------------------------------------------------------------------------------------------------------

COLUMNS = ["sources", "chunks", "chunk_chars", "primary %", "secondary %", "community %", "deny chunks", "docs %",
           "source %", "mailing-list %", "forum %", "blog %", "stale chunks", "dup paragraphs", "max chunks/URL", "at budget"]


def row_values(s: dict[str, Any]) -> list[Any]:
    pc = lambda x: round(100 * x, 1)  # noqa: E731
    return [s["sources"], s["chunks"], s["chunk_chars"], pc(s["tier_share"]["primary"]), pc(s["tier_share"]["secondary"]),
            pc(s["tier_share"]["community"]), s["deny_chunks"], pc(s["type_share"]["docs"]), pc(s["type_share"]["source"]),
            pc(s["type_share"]["mailing-list"]), pc(s["type_share"]["forum"]), pc(s["type_share"]["blog"]),
            s["stale_chunks"], s["duplicate_paragraphs"], s["max_chunks_per_url"],
            f'{s["contexts_at_budget"]}/{s["contexts"]}']


def topic_label(meta: dict[str, Any]) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from export_context import EXPERIMENTS

    return EXPERIMENTS.get((meta.get("topic"), meta.get("profile"), meta.get("report_type")), meta.get("topic") or "?")


def markdown_table(runs: list[dict[str, Any]], by_topic: bool = False) -> str:
    head = "| run | topic | " + " | ".join(COLUMNS) + " |"
    lines = [head, "|" + "---|" * (len(COLUMNS) + 2)]
    groups: dict[str, list[list[Any]]] = {}
    for r in runs:
        label = topic_label(r["meta"])
        vals = row_values(r["summary"])
        groups.setdefault(label, []).append(vals)
        lines.append(f'| {r["meta"].get("run_id")} | {label} | ' + " | ".join(str(v) for v in vals) + " |")
    if by_topic:
        for label, rows in sorted(groups.items()):
            mean = []
            for i in range(len(COLUMNS)):
                col = [x[i] for x in rows]
                if isinstance(col[0], str):  # "k/n" at budget
                    mean.append(f"{sum(int(c.split('/')[0]) for c in col)}/{sum(int(c.split('/')[1]) for c in col)}")
                else:
                    mean.append(round(sum(col) / len(col), 1))
            lines.append(f"| **mean** ({len(rows)}) | {label} | " + " | ".join(f"**{v}**" for v in mean) + " |")
    return "\n".join(lines)


def problem_lists(runs: list[dict[str, Any]]) -> str:
    """Per topic: URLs of type mailing-list / forum and stale versions that reached the context (input of MP-11, MP-12)."""
    topics: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for r in runs:
        label = topic_label(r["meta"])
        for c in (x for ctx_ in r["contexts"] for x in ctx_["chunk_list"]):
            for cat, hit in (("mailing-list", c["type"] == "mailing-list"), ("forum", c["type"] == "forum"), ("stale", c["stale"])):
                if hit:
                    e = topics.setdefault(label, {}).setdefault(cat, {}).setdefault(
                        c["url"], {"tier": c["tier"], "version": c["version"], "runs": set(), "chars": 0})
                    e["runs"].add(r["meta"].get("run_id"))
                    e["chars"] += c["chars"]
    out = []
    for label in sorted(topics):
        out.append(f"#### {label}")
        for cat in ("mailing-list", "forum", "stale"):
            items = topics[label].get(cat, {})
            out.append(f"- **{cat}** ({len(items)} URL): " + ("нет" if not items else ""))
            for url, e in sorted(items.items(), key=lambda kv: -kv[1]["chars"]):
                out.append(f"  - {url} — {e['tier']}, version {e['version']}, в {len(e['runs'])} прогонах, {e['chars']} симв.")
    return "\n".join(out)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+", help="run folder, trace.json or evals/contexts/<run_id>.json")
    ap.add_argument("--profile", help="profile id (default: from the run metadata)")
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET, help="context budget in characters (default 49152)")
    ap.add_argument("--table", action="store_true", help="markdown table, one row per run")
    ap.add_argument("--by-topic", action="store_true", help="with --table: add the mean per topic")
    ap.add_argument("--lists", action="store_true", help="per topic: mailing-list, forum and stale URLs in the contexts")
    ap.add_argument("--pair", action="store_true", help="compare the first 10 sources of exactly two runs")
    args = ap.parse_args(argv)
    runs = [analyze_run(Path(p), args.profile, args.budget) for p in args.runs]
    if args.pair:
        if len(runs) != 2:
            ap.error("--pair needs exactly two runs")
        print(json.dumps(compare_pair(runs[0], runs[1]), indent=2))
    elif args.lists:
        print(problem_lists(runs))
    elif args.table:
        print(markdown_table(runs, args.by_topic))
    else:
        for r in runs:
            for c in r["contexts"]:
                c.pop("chunk_list", None) if len(args.runs) > 1 else None
        print(json.dumps(runs if len(runs) > 1 else runs[0], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
