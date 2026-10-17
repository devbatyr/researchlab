#!/usr/bin/env python3
"""MP-44 offline check of the grounding validator (no network, no cluster, no search API).

For each run folder (report.md + trace.json) the validator is run on the report text (earlier markers stripped) and on the context
the bot gives it (`content.context` of the trace, as runner.py does), twice: the version of grounding.py at --before-rev (default: the
last commit before MP-44) and the working tree. For every token flagged `not found in sources`:
  false  the token is in the context as a whole segment (between `_` and the borders: `SPE` in `SPI_CR1_SPE`), or it is in the noise
         dictionary (STOP_WORDS), or - for a number with a unit / a hex value - the number is in the context next to that unit in
         any case or spacing;
  real   anything else.
`rule` is what removed a flag: noise (STOP_WORDS), segment (whole-segment match), code/table (not extracted from ``` blocks and `|---|`
rows), other.

  scripts/grounding_eval.py [--before-rev REV] [--json] RUN_DIR [RUN_DIR ...]
  scripts/grounding_eval.py --set base|wave2|e4 ...      # the sets of plans/04 section 4
  scripts/grounding_eval.py --mp42 --set base|wave2        # MP-42 / MP-45: quality v2 fields and the sources banner line of each run
  scripts/grounding_eval.py --mp40 --before-rev 82132b3 --set base|wave2   # MP-40: after MP-44 -> after MP-40 (cited sources), see evaluate_mp40
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "telegram_bot"))

from app.domain import grounding as new  # noqa: E402

SETS = {
    "base": {"E1": ["h7az3u6r", "zxnso2zv"], "E2": ["2shfts2m", "erinejiw"], "E3": ["2k6s344w", "gvnmiz4a"], "E4": ["ezvqh5zl", "kalaf62y"]},
    "wave2": {"E1": ["r6pdqqg6", "2ybh6qi5"], "E2": ["aqcubw2c", "6njfapaw"], "E3": ["wpg45g64", "3z7vz3of"],
              "E4": ["s3qpfyww", "6rqlite6"], "E6": ["wvronenc", "vx5z3v7m"]},
}


def load_before(rev: str) -> types.ModuleType:
    src = subprocess.run(["git", "show", f"{rev}:telegram_bot/app/domain/grounding.py"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    mod = types.ModuleType("grounding_before")
    sys.modules["grounding_before"] = mod  # dataclasses need the module in sys.modules
    exec(compile(src, f"grounding@{rev}", "exec"), mod.__dict__)
    return mod


def find_run(rid: str) -> Path:
    hits = sorted(glob.glob(str(ROOT / "outputs" / "*" / f"*_{rid}")))
    if not hits:
        sys.exit(f"no run folder for {rid}")
    return Path(hits[0])


def context_of(run: Path) -> str:
    content = (json.loads((run / "trace.json").read_text(encoding="utf-8")).get("content") or {})
    raw = content.get("context")
    return raw if isinstance(raw, str) else "\n\n".join(c for c in (raw or []) if isinstance(c, str))


def is_false(token: str, ftype: str, ctx: str) -> bool:
    if token.upper() in new.STOP_WORDS:
        return True
    if ftype == "measurement":
        m = re.match(r"^([\d\s.,\xa0]+?)\s*(\D.*)$", token)
        return bool(m) and re.search(rf"(?<![\w.]){re.escape(m.group(1).strip())}\s*-?\s*{re.escape(m.group(2).strip())}", ctx, re.I) is not None
    if ftype == "hex":
        return re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", ctx, re.I) is not None
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", ctx, re.I) is not None


def flagged(mod, report: str, ctx: str) -> dict[str, str]:
    facts = mod.extract_verifiable_facts_with_context(report)
    out = {}
    for tok, ftype, near in facts:
        if not mod.is_fact_in_context(tok, ftype, ctx, near):
            out[tok] = ftype.value if hasattr(ftype, "value") else str(ftype)
    return out


def removed_by(token: str, report: str, rep_before: dict[str, str]) -> str:
    if token.upper() in new.STOP_WORDS:
        return "noise"
    if token not in new.extract_verifiable_facts_with_context(report) and token not in {t for t, _, _ in new.extract_verifiable_facts_with_context(report)}:
        return "code/table"
    return "segment"


def evaluate(run: Path, before) -> dict:
    ctx = context_of(run)
    raw = (run / "report.md").read_text(encoding="utf-8")
    report = new.strip_grounding_annotations(raw)
    fb, fa = flagged(before, report, ctx), flagged(new, report, ctx)
    kinds = lambda d: {t: is_false(t, k, ctx) for t, k in d.items()}  # noqa: E731
    kb, ka = kinds(fb), kinds(fa)
    removed = {t: removed_by(t, report, fb) for t in fb if t not in fa}
    return {"run": run.name.rsplit("_", 1)[-1], "markers_in_report": raw.count("⚠️[not found in sources]"),
            "before": {"n": len(fb), "false": sum(kb.values()), "real": len(fb) - sum(kb.values())},
            "after": {"n": len(fa), "false": sum(ka.values()), "real": len(fa) - sum(ka.values())},
            "tokens_before": {t: ("false" if kb[t] else "real") for t in fb}, "tokens_after": {t: ("false" if ka[t] else "real") for t in fa},
            "removed": {t: {"was": "false" if kb[t] else "real", "rule": r} for t, r in removed.items()},
            "added": [t for t in fa if t not in fb]}


def evaluate_mp40(run: Path, before) -> dict:
    """After MP-44 (`before`, whole-context check) against the working tree (cited-source check) on one run."""
    content = json.loads((run / "trace.json").read_text(encoding="utf-8")).get("content") or {}
    raw_ctx = content.get("context")
    ctxs = [raw_ctx] if isinstance(raw_ctx, str) else [c for c in (raw_ctx or []) if isinstance(c, str)]
    ctx = "\n\n".join(ctxs)
    smap = new.parse_source_map(content.get("source_map"))
    raw = (run / "report.md").read_text(encoding="utf-8")
    report = new.strip_grounding_annotations(raw)
    if smap:  # as runner.py: the model's own sources section / the appended References are not part of the checked text
        report, _ = new.remove_sources_sections(report)
    fb = flagged(before, report, ctx)
    res = new.verify_grounding(report, ctxs, smap)
    ftypes = {t: k.value for t, k, _ in new.extract_verifiable_facts_with_context(report)}
    texts = new.source_texts(ctx, smap)
    units = new.report_units(new.strip_non_prose(report))
    fa = {t: ftypes.get(t, "register_bit") for t in res.ungrounded_facts}
    elsewhere = []
    for t in res.grounded_elsewhere:
        cited = sorted({n for _, cs in new._citing_units(t, units) for n in cs})
        found = [n for n, tx in texts.items() if new.is_fact_in_context(t, new.FactType(ftypes[t]), tx, None, require_anchor=False)]
        sent = next((u.strip() for u, cs in new._citing_units(t, units) if cs), "")
        elsewhere.append({"token": t, "cited": cited, "found_in": found, "sentence": sent[:220]})
    lab = lambda d: {t: is_false(t, k, ctx) for t, k in d.items()}  # noqa: E731
    kb, ka = lab(fb), lab(fa)
    real_before_gone = {t: ("elsewhere" if t in res.grounded_elsewhere else "by_cited" if t in res.grounded_by_cited else "not extracted") for t, v in kb.items() if not v and t not in fa}
    return {"run": run.name.rsplit("_", 1)[-1], "mode": res.mode,
            "before": {"n": len(fb), "false": sum(kb.values()), "real": len(fb) - sum(kb.values())},
            "after": {"n": len(fa), "false": sum(ka.values()), "real": len(fa) - sum(ka.values())},
            "false_after": [t for t, v in ka.items() if v], "real_after": [t for t, v in ka.items() if not v],
            "elsewhere": elsewhere, "by_cited": len(res.grounded_by_cited), "uncited_facts": len(res.uncited_facts),
            "uncited_numbers": res.uncited_numbers, "code_ungrounded": res.code_ungrounded, "real_before_gone": real_before_gone}


def main_mp40(a) -> int:
    before = load_before(a.before_rev)
    runs: list[tuple[str, Path]] = []
    for name in (["base", "wave2"] if a.set == "e4" else [a.set]):
        for topic, ids in SETS[name].items():
            if a.set == "e4" and topic != "E4":
                continue
            runs += [(f"{name}/{topic}", find_run(i)) for i in ids]
    results = [(label, evaluate_mp40(p, before)) for label, p in runs]
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
        return 0
    print("| набор/тема | прогон | режим | ungrounded до (всего/ложных/настоящих) | ungrounded после (всего/ложных/настоящих) | by_cited | elsewhere | uncited_facts | uncited numbers | code not found |\n|---|---|---|---|---|---|---|---|---|---|")
    for label, r in results:
        b, f = r["before"], r["after"]
        print(f"| {label} | {r['run']} | {r['mode']} | {b['n']}/{b['false']}/{b['real']} | {f['n']}/{f['false']}/{f['real']} | {r['by_cited']} | {len(r['elsewhere'])} | {r['uncited_facts']} | {len(r['uncited_numbers'])} | {len(r['code_ungrounded'])} |")
    for label, r in results:
        print(f"\n#### {label} {r['run']}: ложные после: {r['false_after']}; настоящие после: {r['real_after']}; настоящие до, которых нет после: {r['real_before_gone']}; code: {r['code_ungrounded']}")
        for e in r["elsewhere"]:
            print(f"  - elsewhere `{e['token']}` cited {e['cited']} found in {e['found_in']}: {e['sentence']}")
    return 0


def evaluate_mp42(run: Path) -> dict:
    """The fields runner.py computes after the grounding check (quality v2) for one saved run."""
    from app.domain.context_analysis import analyze_contexts, quality_context
    from app.domain.profiles import get_profile
    from app.domain.source_meta import doc_key, tier as tier_of, version as version_of, version_key
    from app.services import quality as q

    content = json.loads((run / "trace.json").read_text(encoding="utf-8")).get("content") or {}
    raw_ctx = content.get("context")
    ctxs = [raw_ctx] if isinstance(raw_ctx, str) else [c for c in (raw_ctx or []) if isinstance(c, str)]
    smap = new.parse_source_map(content.get("source_map"))
    report = new.strip_grounding_annotations((run / "report.md").read_text(encoding="utf-8"))
    citations = {}
    if smap:
        report, _ = new.remove_sources_sections(report)
        citations = new.analyze_citations(report, smap)
    res = new.verify_grounding(report, ctxs, smap)
    pid = (re.search(r"(?m)^profile:\s*\"?(\w+)", (run / "report.md").read_text(encoding="utf-8")) or [None, "systems"])[1]
    ctx_block = None
    if ctxs:
        _, summary = analyze_contexts(ctxs, get_profile(pid), content.get("source_map"))
        ctx_block = quality_context(summary, content.get("context_stats"))
    v2 = q.quality_v2(report, ctxs, smap, citations.get("cited", []), len(res.uncited_facts), ctx_block)
    llm = q.extract_llm_stats({"content": content}, 32768)
    headers = q.parse_source_headers(ctxs)
    # what the URLs alone say about the cited sources (traces without header metadata): not a product feature, an aside for the reader of this table
    from_urls = []
    newest = {}
    for n in smap:
        u = smap[n]
        v = version_of(u)
        if v and (doc_key(u) not in newest or version_key(v) > newest[doc_key(u)][0]):
            newest[doc_key(u)] = (version_key(v), v)
    for n in citations.get("cited", []):
        u = smap[n]
        v = version_of(u)
        if v and version_key(v) < newest[doc_key(u)][0]:
            from_urls.append(f"[{n}] {u} {v} (newest {newest[doc_key(u)][1]})")
    return {"run": run.name.rsplit("_", 1)[-1], "headers": len(headers), "cited": len(citations.get("cited", [])), **v2,
            "max_prompt_tokens": llm.get("max_prompt_tokens"), "banner": q.sources_banner_line(v2["stale_sources"], v2["weak_sources"]),
            "degraded": bool(smap) and v2["citations_per_1k"] == 0, "stale_from_urls": from_urls}


def main_mp42(a) -> int:
    runs = []
    for name in (["base", "wave2"] if a.set == "e4" else [a.set]):
        for topic, ids in SETS[name].items():
            runs += [(f"{name}/{topic}", find_run(i)) for i in ids]
    results = [(label, evaluate_mp42(p)) for label, p in runs]
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
        return 0
    print("| набор/тема | прогон | заголовков с метаданными | citations_per_1k | uncited_facts | primary_share | stale | weak | max_prompt_tokens | строка баннера MP-42 |\n|---|---|---|---|---|---|---|---|---|---|")
    for label, r in results:
        ps = "—" if r["primary_share"] is None else f"{r['primary_share']:g}"
        print(f"| {label} | {r['run']} | {r['headers']} | {r['citations_per_1k']} | {r['uncited_facts']} | {ps} | {r['stale_sources_count']} | {r['weak_sources_count']} | {r['max_prompt_tokens'] or '—'} | {r['banner'].replace('> ⚠️ ', '') or ('—' if r['headers'] else '— (нет заголовков)')} |")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="*")
    ap.add_argument("--before-rev", default="763e5fe")
    ap.add_argument("--set", choices=["base", "wave2", "e4"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--mp40", action="store_true")
    ap.add_argument("--mp42", action="store_true")
    a = ap.parse_args()
    if a.mp40:
        return main_mp40(a)
    if a.mp42:
        return main_mp42(a)
    before = load_before(a.before_rev)
    runs: list[tuple[str, Path]] = [("?", find_run(r) if "/" not in r else Path(r)) for r in a.runs]
    for name in (["base", "wave2"] if a.set == "e4" else [a.set] if a.set else []):
        for topic, ids in SETS[name].items():
            if a.set == "e4" and topic != "E4":
                continue
            runs += [(f"{name}/{topic}", find_run(i)) for i in ids]
    results = [(label, evaluate(p, before)) for label, p in runs]
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
        return 0
    print("| набор/тема | прогон | пометок в report.md | до | ложных до | настоящих до | после | ложных после | настоящих после |\n|---|---|---|---|---|---|---|---|---|")
    for label, r in results:
        b, f = r["before"], r["after"]
        print(f"| {label} | {r['run']} | {r['markers_in_report']} | {b['n']} | {b['false']} | {b['real']} | {f['n']} | {f['false']} | {f['real']} |")
    for label, r in results:
        print(f"\n#### {label} {r['run']}")
        print("до:", ", ".join(f"{t} [{k}]" for t, k in r["tokens_before"].items()) or "-")
        print("снято:", ", ".join(f"{t} [{v['was']}, {v['rule']}]" for t, v in r["removed"].items()) or "-")
        print("осталось:", ", ".join(f"{t} [{k}]" for t, k in r["tokens_after"].items()) or "-")
        if r["added"]:
            print("новые:", ", ".join(r["added"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
