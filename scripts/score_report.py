#!/usr/bin/env python3
"""Automatic score of a report against a golden file (MP-02): regression check, not a replacement of manual review.

  scripts/score_report.py outputs/2026-10-15/<run folder>            # golden is picked by the topic in the frontmatter
  scripts/score_report.py report.md --golden evals/golden/raft.yaml --json
  scripts/score_report.py --table dir1 dir2 ...                      # one Markdown row per report

Scored text: the report body without the frontmatter, the leading warning banner, inline validator markers and the
Sources/References sections. Matching is case-insensitive.

Golden file (evals/golden/*.yaml): topic, profile, tone, must_mention, must_not_claim[{pattern, why}], off_topic,
numbers_need_citation. A must_mention item is a literal term; `a|b` means "any of"; terms match on identifier
boundaries (so `CAS` does not match "cases"). must_not_claim patterns are regular expressions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DIR = ROOT / "evals" / "golden"
QUOTE_RADIUS = 80
NO_CITATIONS = "n/a (до MP-20)"

SOURCES_TITLE_RE = re.compile(
    r"^(?:\d+[\.\)]\s*)?(?:Sources|References|Reference\s+List|Source\s+Documents|Sources\s+and\s+References|"
    r"Bibliography|Источники|Ссылки)(?:\s+\(collected automatically\))?\s*:?$",
    re.I,
)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
MARKER_RE = re.compile(r"\s*⚠️\[(?:not found in sources|CJK)\]")
UNITS = (
    r"ns|µs|μs|us|ms|s|sec|seconds?|cycles?|bytes?|B|KB|KiB|MB|MiB|GB|GiB|TB|Gbps|Mbps|Gb/s|Mb/s|Mpps|pps|IOPS|Hz|kHz|"
    r"MHz|GHz|%|bits?|ticks?"
)
NUMBER_UNIT_RE = re.compile(rf"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?({UNITS})(?![\w])")
CITATION_RE = re.compile(r"(?<![\w)`\]])\[\d+(?:\s*[,–-]\s*\d+)*\]")


# ---- text preparation -----------------------------------------------------------------------------------------------


def split_frontmatter(md: str) -> tuple[dict[str, str], str]:
    m = re.match(r"^---\n(.*?)\n---\n", md, flags=re.DOTALL)
    if not m:
        return {}, md
    fm: dict[str, str] = {}
    for line in m.group(1).splitlines():
        km = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if km and km.group(2):
            fm[km.group(1)] = km.group(2).strip().strip('"')
    return fm, md[m.end():]


def parse_sections(body: str) -> list[dict[str, Any]]:
    """[{level, title, text}] - text runs to the next heading of any level; text before the first heading is dropped."""
    sections: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    in_fence = False
    for line in body.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else HEADING_RE.match(line)
        if m:
            cur = {"level": len(m.group(1)), "title": m.group(2), "lines": []}
            sections.append(cur)
        elif cur is not None:
            cur["lines"].append(line)
    return [{"level": s["level"], "title": s["title"], "text": "\n".join(s["lines"])} for s in sections]


def clean_body(md: str) -> tuple[dict[str, str], str]:
    """Frontmatter + the text that is scored (see module docstring)."""
    fm, text = split_frontmatter(md)
    lines = text.lstrip("\n").splitlines()
    while lines and (lines[0].startswith(">") or not lines[0].strip()):
        lines.pop(0)
    text = MARKER_RE.sub("", "\n".join(lines))
    kept: list[str] = []
    skip_level: int | None = None
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if skip_level is None and SOURCES_TITLE_RE.match(m.group(2).strip(" *")):
                skip_level = level
        if skip_level is None:
            kept.append(line)
    return fm, "\n".join(kept)


# ---- golden ---------------------------------------------------------------------------------------------------------


def norm_topic(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def load_golden(path: Path) -> dict[str, Any]:
    g = yaml.safe_load(path.read_text(encoding="utf-8"))
    g.setdefault("must_mention", [])
    g.setdefault("must_not_claim", [])
    g.setdefault("off_topic", [])
    g["_path"] = str(path)
    return g


def find_golden(topic: str, golden_dir: Path = GOLDEN_DIR) -> Path | None:
    want = norm_topic(topic)
    for p in sorted(golden_dir.glob("*.yaml")):
        g = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if norm_topic(g.get("topic", "")) == want:
            return p
    return None


# ---- scoring --------------------------------------------------------------------------------------------------------


def term_regex(term: str) -> re.Pattern[str]:
    """`a|b` -> any of; every alternative must stand on identifier boundaries."""
    alts = [a.strip() for a in term.split("|") if a.strip()]
    return re.compile("|".join(rf"(?<![\w]){re.escape(a)}(?![\w])" for a in alts), re.I)


def quote(text: str, start: int, end: int) -> str:
    chunk = text[max(0, start - QUOTE_RADIUS):end + QUOTE_RADIUS]
    return re.sub(r"\s+", " ", chunk).strip()


def score_must_mention(body: str, items: list[str]) -> dict[str, Any]:
    missing = [t for t in items if not term_regex(t).search(body)]
    pct = round(100 * (len(items) - len(missing)) / len(items), 1) if items else None
    return {"total": len(items), "found": len(items) - len(missing), "percent": pct, "missing": missing}


def score_must_not_claim(body: str, rules: list[dict[str, str]]) -> dict[str, Any]:
    hits = []
    for rule in rules:
        rx = re.compile(rule["pattern"], re.I)
        found = [{"pattern": rule["pattern"], "why": rule.get("why", ""), "quote": quote(body, m.start(), m.end())}
                 for m in rx.finditer(body)]
        hits.extend(found)
    return {"patterns_hit": len({h["pattern"] for h in hits}), "occurrences": len(hits), "hits": hits}


def score_off_topic(sections: list[dict[str, Any]], terms: list[str]) -> dict[str, Any]:
    found = []
    for sec in sections:
        for term in terms:
            rx = term_regex(term)
            if rx.search(sec["title"]):
                found.append({"heading": sec["title"], "term": term, "reason": "in heading"})
            elif len(rx.findall(sec["text"])) >= 2:
                found.append({"heading": sec["title"], "term": term, "reason": f"{len(rx.findall(sec['text']))} mentions"})
    return {"sections": len({f["heading"] for f in found}), "hits": found}


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n", text) if s.strip()]


def score_numbers(body: str) -> dict[str, Any]:
    """Numbers with units and how many sit in a sentence with a [n] citation. [n] exists only after MP-20."""
    text = re.sub(r"```.*?```", "", body, flags=re.S)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    text = re.sub(r"https?://\S+", "", text)
    total = cited = 0
    for sent in _sentences(text):
        n = len(NUMBER_UNIT_RE.findall(sent))
        total += n
        if n and CITATION_RE.search(sent):
            cited += n
    return {"total": total, "with_citation": cited, "citations_available": bool(CITATION_RE.search(text))}


def score_report(report_path: Path, golden: dict[str, Any]) -> dict[str, Any]:
    fm, body = clean_body(report_path.read_text(encoding="utf-8"))
    sections = parse_sections(body)
    return {
        "report": str(report_path),
        "run_id": run_id_of(report_path),
        "golden": golden.get("_path"),
        "topic": fm.get("query", ""),
        "must_mention": score_must_mention(body, golden["must_mention"]),
        "must_not_claim": score_must_not_claim(body, golden["must_not_claim"]),
        "off_topic": score_off_topic(sections, golden["off_topic"]),
        "numbers": score_numbers(body) if golden.get("numbers_need_citation", True) else None,
    }


def run_id_of(report_path: Path) -> str:
    return report_path.resolve().parent.name.rsplit("_", 1)[-1]


# ---- output ---------------------------------------------------------------------------------------------------------

TABLE_HEADER = (
    "| run | must_mention % | missing | must_not_claim (шаблонов / вхождений) | off_topic разделов | числа с единицами / с [n] |\n"
    "|---|---|---|---|---|---|"
)


def table_row(res: dict[str, Any]) -> str:
    mm, nc, ot, nu = res["must_mention"], res["must_not_claim"], res["off_topic"], res["numbers"]
    cited = nu["with_citation"] if nu and nu["citations_available"] else NO_CITATIONS
    nums = f"{nu['total']} / {cited}" if nu else "-"
    return (f"| {res['run_id']} | {mm['percent']} ({mm['found']}/{mm['total']}) | {', '.join(m.replace('|', '/') for m in mm['missing']) or '-'} | "
            f"{nc['patterns_hit']} / {nc['occurrences']} | {ot['sections']} | {nums} |")


def resolve_report(arg: str) -> Path:
    p = Path(arg)
    return p / "report.md" if p.is_dir() else p


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reports", nargs="+", help="report.md or a run folder")
    ap.add_argument("--golden", help="golden YAML (default: picked by the topic in the report frontmatter)")
    ap.add_argument("--golden-dir", default=str(GOLDEN_DIR))
    ap.add_argument("--table", action="store_true", help="Markdown table, one row per report")
    ap.add_argument("--json", action="store_true", help="JSON (default for a single report without --table)")
    args = ap.parse_args()

    results = []
    for arg in args.reports:
        path = resolve_report(arg)
        gpath = Path(args.golden) if args.golden else find_golden(split_frontmatter(path.read_text(encoding="utf-8"))[0].get("query", ""), Path(args.golden_dir))
        if gpath is None:
            print(f"{path}: no golden file for this topic (use --golden)", file=sys.stderr)
            return 2
        results.append(score_report(path, load_golden(gpath)))

    if args.table:
        print(TABLE_HEADER)
        for r in results:
            print(table_row(r))
    else:
        print(json.dumps(results[0] if len(results) == 1 else results, ensure_ascii=False, indent=2))
        if len(results) == 1:
            print("\n" + TABLE_HEADER + "\n" + table_row(results[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
