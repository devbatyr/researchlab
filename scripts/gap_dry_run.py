#!/usr/bin/env python3
"""MP-14 / R-4.3: dry run of the gap rule on the fact sheets of recorded runs - no network, no model.

    python scripts/gap_dry_run.py <run_id> [<run_id> ...]       (E5 is the run whose sheet kind is detailed_main)

For every run (outputs/*/*_<run_id>/trace.json): the aspects with their number of facts and of facts from primary sources, the gaps the rule selects
with their reasons, the text of the queries, include_domains of the primary pass; at the end the upper bound of Tavily credits for the series
(1 credit per query, +1 per query for the open pass, which runs only when the primary pass finds nothing; E5 once, the others twice).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from glob import glob
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
sys.path.insert(0, str(ROOT / "telegram_bot"))
for name in ("researchlab_source_meta", "researchlab_raw", "researchlab_chunking", "researchlab_context", "researchlab_facts", "researchlab_cache",
             "researchlab_search", "researchlab_gaps"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
g = sys.modules["researchlab_gaps"]

from app.domain.profiles import get_profile  # noqa: E402


def main(run_ids: list[str]) -> int:
    total_queries = 0
    upper = 0
    for rid in run_ids:
        found = glob(str(ROOT / "outputs" / "*" / f"*_{rid}" / "trace.json"))
        if not found:
            print(f"{rid}: no trace.json")
            continue
        c = json.load(open(found[0], encoding="utf-8")).get("content") or {}
        sheets = [s for s in c.get("fact_sheets") or [] if isinstance(s, dict)]
        facts = [f for s in sheets for f in s.get("facts") or []]
        aspects = c.get("aspects") or []
        front = (Path(found[0]).parent / "report.md").read_text(encoding="utf-8").split("---", 2)[1]
        meta = {}
        for ln in front.splitlines():
            k, _, v = ln.partition(":")
            if v.strip() and not ln.startswith(" "):
                meta[k.strip()] = v.strip().strip('"')
        topic = meta.get("query", "")
        detailed = any(s.get("kind") == "detailed_main" for s in sheets)
        profile_id = meta.get("profile", "systems")
        prof = get_profile(profile_id)
        primary_domains = list(prof.get("primary_domains") or [])
        numbered = "\n\n".join(str(x) for x in c.get("context") or [])
        tiers = g.tiers_of_numbered(numbered)
        stats = g.aspect_stats(aspects, facts, tiers)
        gaps = g.select_gaps(aspects, facts, 3, tiers, bool(primary_domains))
        queries = g.build_queries(topic, gaps, profile_id)
        mult = 1 if detailed else 2
        total_queries += len(queries) * mult
        upper += len(queries) * 2 * mult
        print(f"== {rid} ({'E5 detailed' if detailed else 'research'}, profile {profile_id}): {topic}")
        print(f"   facts {len(facts)}, sources with a known tier {len(tiers)}, primary sources {sum(1 for t in tiers.values() if t == 'primary')}")
        for a, n, p in stats:
            print(f"   aspect: {a!r}: facts {n}, from primary {p}")
        for gp, q in zip(gaps, queries):
            print(f"   gap: {gp['aspect']!r} reason {gp['reason']}\n     query: {q}")
        if not gaps:
            print("   gaps: none")
        print(f"   include_domains of the primary pass: {primary_domains}")
    print(f"series (E5 once, the others twice): queries {total_queries}, credits upper bound {upper} (each query once in the primary pass and once in the open pass)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
