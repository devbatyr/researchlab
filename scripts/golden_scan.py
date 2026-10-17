#!/usr/bin/env python3
"""2.1-e: run chosen must_not_claim patterns over every report.md in outputs/ and list the hits (no network).

  scripts/golden_scan.py [--since-key SUBSTR ...]       # patterns whose `why` or text contains SUBSTR; default: all
  scripts/golden_scan.py --table                         # pattern x number of runs, then every hit with its quote

The golden file of a report is the one whose topic matches the report (score_report.find_golden). Hits are printed for a manual check.
"""

from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_report as sr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="only patterns that contain one of these substrings (of the pattern text)")
    ap.add_argument("--table", action="store_true")
    a = ap.parse_args()
    rows: dict[tuple[str, str], dict] = {}
    hits: list[tuple[str, str, str, str, str]] = []
    for f in sorted(glob.glob(str(ROOT / "outputs" / "*" / "*" / "report.md"))):
        path = Path(f)
        fm, body = sr.clean_body(path.read_text(encoding="utf-8"))
        gp = sr.find_golden(fm.get("query", ""), ROOT / "evals" / "golden")
        if not gp:
            continue
        g = sr.load_golden(gp)
        for rule in g["must_not_claim"]:
            if a.only and not any(s in rule["pattern"] for s in a.only):
                continue
            key = (gp.stem, rule["pattern"])
            row = rows.setdefault(key, {"runs": set(), "scanned": 0})
            row["scanned"] += 1
            for h in sr.score_must_not_claim(body, [rule])["hits"]:
                row["runs"].add(sr.run_id_of(path))
                hits.append((gp.stem, rule["pattern"], sr.run_id_of(path), path.parent.parent.name, h["quote"]))
    print("| golden | pattern | runs scanned | runs hit |\n|---|---|---|---|")
    for (g, pat), row in rows.items():
        print(f"| {g} | `{pat[:70]}` | {row['scanned']} | {len(row['runs'])} |")
    if a.table:
        print()
        for g, pat, rid, day, quote in hits:
            print(f"- {g} `{pat[:50]}` {day} {rid}: {quote}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
