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
names are not in the trace). A chunk starts with a header line `Source: <url>` (wave 0-1 trace) or `[n] Source: <url>` (numbered
form) followed by `Title:`. n = the number in the header, else `content.source_map`, else the order of the first appearance of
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
from app.domain.source_meta import doc_key, host_of, is_old_marker, source_type, tier, version, version_key  # noqa: E402

DEFAULT_BUDGET = 49152
MIN_PARAGRAPH = 40
HEADER_RE = re.compile(r"(?m)^(?:\[(\d+)\] )?Source: ([^\n]+)\nTitle:")
TIERS = ("primary", "secondary", "community", "deny")
TYPES = ("docs", "source", "mailing-list", "forum", "blog", "other")


# ---- parsing ---------------------------------------------------------------------------------------------------------------


def parse_chunks(context: str) -> list[dict[str, Any]]:
    """Chunks of one context string: n (from the header, may be None), url, title, text, chars."""
    heads = list(HEADER_RE.finditer(context))
    chunks = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(context)
        raw = context[m.start():end]
        body = raw[m.end() - m.start():]
        title, _, text = body.partition("\nContent:")
        chunks.append({
            "n": int(m.group(1)) if m.group(1) else None,
            "url": m.group(2).strip(),
            "title": title.strip(),
            "text": text.strip(),
            "chars": len(raw.rstrip()),
        })
    return chunks


def _paragraph_key(line: str) -> Optional[str]:
    norm = " ".join(line.lower().split())
    return norm if len(norm) >= MIN_PARAGRAPH else None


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


def analyze_context(context: str, profile: dict[str, Any], registry: dict[str, int], source_map: dict[str, str],
                    budget: int = DEFAULT_BUDGET) -> dict[str, Any]:
    chunks = parse_chunks(context)
    by_map = {url: int(n) for n, url in (source_map or {}).items()}
    url_text: dict[str, str] = {}
    for c in chunks:
        url_text[c["url"]] = url_text.get(c["url"], "") + "\n" + c["text"]
    meta_by_url: dict[str, dict[str, Any]] = {}
    for c in chunks:
        u = c["url"]
        if u not in meta_by_url:
            ver = version(u, c["title"])
            meta_by_url[u] = {
                "tier": tier(u, profile), "type": source_type(u, c["title"], url_text[u]),
                "version": ver, "doc_key": doc_key(u), "domain": host_of(u),
            }
    # newest version of every document key in this context (an unversioned or `latest` copy counts as the newest)
    newest: dict[str, tuple] = {}
    for u, m in meta_by_url.items():
        k = version_key(m["version"])
        newest[m["doc_key"]] = max(newest.get(m["doc_key"], k), k)
    seen_paragraphs: set[str] = set()
    out_chunks = []
    dup_count = dup_chars = 0
    for c in chunks:
        u = c["url"]
        m = meta_by_url[u]
        n = c["n"] or by_map.get(u) or registry.setdefault(u, len(registry) + 1)
        stale_rel = version_key(m["version"]) < newest[m["doc_key"]]
        stale = stale_rel or is_old_marker(u, m["version"])
        for line in c["text"].splitlines():
            key = _paragraph_key(line)
            if key is None:
                continue
            if key in seen_paragraphs:
                dup_count += 1
                dup_chars += len(line)
            seen_paragraphs.add(key)
        out_chunks.append({"n": n, "url": u, "domain": m["domain"], "tier": m["tier"], "type": m["type"],
                           "version": m["version"], "doc_key": m["doc_key"], "chars": c["chars"],
                           "stale": stale, "stale_relative": stale_rel})
    total = sum(c["chars"] for c in out_chunks)

    def share(field: str, values: tuple[str, ...]) -> dict[str, float]:
        sums = Counter()
        for c in out_chunks:
            sums[c[field]] += c["chars"]
        return {v: round(sums[v] / total, 4) if total else 0.0 for v in values}

    per_url = Counter(c["url"] for c in out_chunks)
    order: list[str] = []
    for c in out_chunks:
        if c["url"] not in order:
            order.append(c["url"])
    stale_urls = sorted({c["url"] for c in out_chunks if c["stale"]})
    deny = [c for c in out_chunks if c["tier"] == "deny"]
    return {
        "context_chars": len(context),
        "chunks": len(out_chunks),
        "chunk_chars": total,
        "sources": len(order),
        "primary_share": share("tier", TIERS)["primary"],
        "tier_share": share("tier", TIERS),
        "type_share": share("type", TYPES),
        "deny_chunks": len(deny),
        "deny_chars": sum(c["chars"] for c in deny),
        "stale_chunks": sum(1 for c in out_chunks if c["stale"]),
        "stale_urls": stale_urls,
        "duplicate_paragraphs": dup_count,
        "duplicate_chars": dup_chars,
        "max_chunks_per_url": max(per_url.values(), default=0),
        "at_budget": len(context) >= budget,
        "first10": order[:10],
        "chunk_list": out_chunks,
    }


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
    return run


def summarize(per_context: list[dict[str, Any]]) -> dict[str, Any]:
    """Run-level numbers: counts are sums over the contexts, shares are weighted by chunk characters."""
    total = sum(c["chunk_chars"] for c in per_context)

    def weighted(group: str, key: str) -> float:
        return round(sum(c[group][key] * c["chunk_chars"] for c in per_context) / total, 4) if total else 0.0

    urls: list[str] = []
    for c in per_context:
        for u in (x["url"] for x in c["chunk_list"]):
            if u not in urls:
                urls.append(u)
    return {
        "contexts": len(per_context),
        "sources": len(urls),
        "chunks": sum(c["chunks"] for c in per_context),
        "chunk_chars": total,
        "primary_share": weighted("tier_share", "primary"),
        "tier_share": {t: weighted("tier_share", t) for t in TIERS},
        "type_share": {t: weighted("type_share", t) for t in TYPES},
        "deny_chunks": sum(c["deny_chunks"] for c in per_context),
        "deny_chars": sum(c["deny_chars"] for c in per_context),
        "stale_chunks": sum(c["stale_chunks"] for c in per_context),
        "stale_urls": sorted({u for c in per_context for u in c["stale_urls"]}),
        "duplicate_paragraphs": sum(c["duplicate_paragraphs"] for c in per_context),
        "max_chunks_per_url": max((c["max_chunks_per_url"] for c in per_context), default=0),
        "contexts_at_budget": sum(1 for c in per_context if c["at_budget"]),
        "first10": urls[:10],
    }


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
