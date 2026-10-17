#!/usr/bin/env python3
"""MP-41 step 1: offline measurement of the claim judge (Ollama directly, no cluster change, Tavily 0).

  scripts/judge_eval.py labels   --model gemma4:12b [--think] [--out evals/judge_results/NAME.json]
  scripts/judge_eval.py report   --model gemma4:12b [--think] RUN_ID ...      # every claim with [n] of saved reports, for a manual check
  scripts/judge_eval.py summary  evals/judge_results/*.json                   # the table of configurations

`labels` judges evals/judge_labels.yaml: each statement against the chunks of the sources it cites only (source header
`[n] Source | Tier | Type | Version`, derived from the URL when the trace has no header metadata). Per configuration: precision and
recall of the class "error" (not_supported + contradicted + proposal_or_outdated against supported), the three H2 errors, false marks on
true statements, seconds per claim and per run, the confusion matrix, VRAM (/api/ps). The Ollama server is shared with the cluster:
before a series the script checks that `runs` has no row with status running (kubectl, read only) and waits otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import glob
import json
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "telegram_bot"))

import aiohttp  # noqa: E402

from app.domain import grounding as g  # noqa: E402
from app.domain.profiles import get_profile  # noqa: E402
from app.domain.source_meta import is_old_marker, source_type, tier, version  # noqa: E402
from app.services import quality as q  # noqa: E402
from app.services.judge import Claim, Source, is_error_verdict, judge_claims  # noqa: E402

OLLAMA = "http://192.168.1.20:11434"
LABELS = ROOT / "evals" / "judge_labels.yaml"
ERROR_LABELS = ("not_supported", "contradicted", "proposal_or_outdated")
FOUR = ("supported", "not_supported", "contradicted", "proposal_or_outdated")
VERDICT_COLS = ("supported", "not_supported", "contradicted", "proposal_or_outdated", "cannot_tell", "skipped_gap")
H2 = ("h01", "h02", "h03")  # RXONLY in CR2, SSOE in CR1, 2^BR (on a real E4 source); h04, h05 are real wave-0 lines


# ---- cluster guard ------------------------------------------------------------------------------------------------------------


def running_runs() -> int | None:
    """Rows of `runs` in status running (kubectl exec psql, read only); None if the cluster cannot be asked."""
    cmd = ["kubectl", "-n", "researchlab", "exec", "researchlab-postgres-0", "--", "sh", "-c",
           "psql -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\" -tAc \"select count(*) from runs where status in ('running','queued')\""]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip()
        return int(out)
    except (ValueError, subprocess.SubprocessError, OSError):
        return None


def wait_idle(max_wait_s: int = 900) -> None:
    t0 = time.time()
    while True:
        n = running_runs()
        if n == 0:
            return
        if n is None:
            print("WARNING: could not read `runs`; continuing without the idle check", file=sys.stderr)
            return
        if time.time() - t0 > max_wait_s:
            sys.exit(f"cluster busy ({n} running) for {max_wait_s} s: stop")
        print(f"cluster busy ({n} running), waiting 30 s", file=sys.stderr)
        time.sleep(30)


# ---- sources of a label --------------------------------------------------------------------------------------------------------


def _run_dir(rid: str) -> Path:
    return Path(glob.glob(str(ROOT / "outputs" / "*" / f"*_{rid}"))[0])


_RUN_CACHE: dict[str, dict[str, Any]] = {}


def load_run(rid: str) -> dict[str, Any]:
    if rid in _RUN_CACHE:
        return _RUN_CACHE[rid]
    d = _run_dir(rid)
    content = json.loads((d / "trace.json").read_text(encoding="utf-8")).get("content") or {}
    ctxs = [c for c in (content.get("context") or []) if isinstance(c, str)]
    smap = g.parse_source_map(content.get("source_map"))
    fm = re.search(r"(?m)^profile:\s*\"?(\w+)", (d / "report.md").read_text(encoding="utf-8"))
    run = {"dir": d, "ctxs": ctxs, "smap": smap, "texts": g.source_texts("\n\n".join(ctxs), smap) if smap else {},
           "headers": q.parse_source_headers(ctxs), "profile": get_profile(fm.group(1) if fm else "systems")}
    _RUN_CACHE[rid] = run
    return run


def make_source(run: dict[str, Any], n: int, url: str, text: str) -> Source:
    """Header fields from the context header when it has them, else from the URL and the text (traces before core 0.3.15)."""
    h = run["headers"].get(url)
    if h:
        return Source(n, url, text, h["tier"], h["type"], h["version"], bool(h["old"]))
    ver = version(url, "")
    typ = source_type(url, "", text)
    if re.match(r"^https?://(?:www\.)?lwn\.net/Articles/\d+", url, re.I):
        typ = "article"
    return Source(n, url, text, tier(url, run["profile"]), typ, ver, is_old_marker(url, ver))


def resolve(label: dict[str, Any]) -> tuple[dict[int, Source], Claim]:
    run = load_run(label["run_id"])
    sources: dict[int, Source] = {}
    if label.get("cited_urls"):  # wave-0 reports cite by author and year: the URL is named in the label
        ctx = "\n".join(run["ctxs"])
        for i, url in enumerate(label["cited_urls"], 1):
            blocks = [b.split("\n", 1)[1] for b in re.split(r"(?m)^Source: ", ctx) if b.startswith(url)]
            sources[i] = make_source(run, i, url, "\n".join(blocks))
        return sources, Claim(0, label["statement"], tuple(sources))
    for n in label["cited"]:
        url = run["smap"].get(n)
        if url and run["texts"].get(n):
            sources[n] = make_source(run, n, url, run["texts"][n])
    return sources, Claim(0, label["statement"], tuple(label["cited"]))


# ---- metrics --------------------------------------------------------------------------------------------------------------------


def metrics(labels: list[dict[str, Any]], verdicts: dict[str, str]) -> dict[str, Any]:
    normal = [x for x in labels if x.get("group", "normal") == "normal"]
    tp = sum(1 for x in normal if x["label"] in ERROR_LABELS and is_error_verdict(verdicts.get(x["id"], "")))
    fn = sum(1 for x in normal if x["label"] in ERROR_LABELS and not is_error_verdict(verdicts.get(x["id"], "")))
    fp = sum(1 for x in normal if x["label"] == "supported" and is_error_verdict(verdicts.get(x["id"], "")))
    matrix = {lab: Counter(verdicts.get(x["id"], "missing") for x in normal if x["label"] == lab) for lab in FOUR}
    probe = [x for x in labels if x.get("group") == "source_wrong"]
    return {
        "claims": len(normal), "errors": tp + fn, "supported": sum(1 for x in normal if x["label"] == "supported"),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None, "recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "h2_caught": sum(1 for i in H2 if is_error_verdict(verdicts.get(i, ""))), "h2_of": len(H2),
        "h2_real_caught": sum(1 for i in ("h04", "h05") if is_error_verdict(verdicts.get(i, ""))),
        "false_marks": [x["id"] for x in normal if x["label"] == "supported" and is_error_verdict(verdicts.get(x["id"], ""))],
        "missed": [x["id"] for x in normal if x["label"] in ERROR_LABELS and not is_error_verdict(verdicts.get(x["id"], ""))],
        "confusion": {lab: {v: matrix[lab].get(v, 0) for v in VERDICT_COLS} for lab in FOUR},
        "source_wrong_probe": {x["id"]: verdicts.get(x["id"]) for x in probe},
    }


async def vram(model: str) -> dict[str, Any]:
    async with aiohttp.ClientSession() as s, s.get(f"{OLLAMA}/api/ps") as r:
        for m in (await r.json()).get("models", []):
            if m.get("name", "").startswith(model.split(":")[0]) or m.get("model") == model:
                return {"name": m.get("name"), "size_mb": round(m.get("size", 0) / 2**20), "size_vram_mb": round(m.get("size_vram", 0) / 2**20),
                        "context_length": m.get("context_length")}
    return {}


async def run_labels(model: str, think: bool, out: Path) -> None:
    labels = yaml.safe_load(LABELS.read_text(encoding="utf-8"))["labels"]
    by_run: dict[str, list[dict[str, Any]]] = {}
    for x in labels:
        by_run.setdefault(x["run_id"], []).append(x)
    wait_idle()
    verdicts: dict[str, str] = {}
    details: dict[str, Any] = {}
    stats: dict[str, Any] = {"calls": 0, "seconds": 0.0, "prompt_tokens": 0, "output_tokens": 0, "failed_calls": 0, "per_run": {}}
    vram_info: dict[str, Any] = {}
    t_all = time.monotonic()
    for rid, items in by_run.items():
        sources_all: dict[int, Source] = {}
        claims: list[Claim] = []
        for i, x in enumerate(items, 1):
            srcs, claim = resolve(x)
            # sources of different labels can share a number: the number is made unique per label for the call, the claim text keeps its own
            remap = {n: 1000 * i + n for n in srcs}
            for n, s in srcs.items():
                sources_all[remap[n]] = Source(n, s.url, s.text, s.tier, s.type, s.version, s.old)
            claims.append(Claim(i, claim.text, tuple(remap[n] for n in claim.cited)))
        t0 = time.monotonic()
        v, st = await judge_claims(sources_all, claims, base_url=OLLAMA, model=model, think=think, deadline_s=1800, num_predict=6144 if think else 2048)  # the 3-minute limit is applied per report in `report`
        dt = time.monotonic() - t0
        if not vram_info:
            vram_info = await vram(model)
        for i, x in enumerate(items, 1):
            r = v.get(i, {"verdict": "missing", "reason": "", "quote": ""})
            verdicts[x["id"]] = r["verdict"]
            details[x["id"]] = {**r, "label": x["label"]}
        stats["calls"] += st.calls
        stats["seconds"] += st.seconds
        stats["prompt_tokens"] += st.prompt_tokens
        stats["output_tokens"] += st.output_tokens
        stats["failed_calls"] += st.failed_calls
        stats["skipped_gap_statements"] = stats.get("skipped_gap_statements", 0) + st.skipped_gap_statements
        stats["per_run"][rid] = {"claims": len(items), "seconds": round(dt, 1), "calls": st.calls}
        print(f"{model} think={think} {rid}: {len(items)} claims, {st.calls} calls, {dt:.0f} s", file=sys.stderr)
    m = metrics(labels, verdicts)
    stats["wall_seconds"] = round(time.monotonic() - t_all, 1)
    stats["seconds_per_claim"] = round(stats["seconds"] / max(len(labels), 1), 2)
    res = {"model": model, "think": think, "metrics": m, "stats": stats, "vram": vram_info, "verdicts": details}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"model": model, "think": think, **{k: m[k] for k in ("precision", "recall", "h2_caught", "false_marks")}, "wall_s": stats["wall_seconds"], "vram": vram_info}, ensure_ascii=False))


async def run_report(model: str, think: bool, rids: list[str], out: Path) -> None:
    wait_idle()
    result: dict[str, Any] = {}
    for rid in rids:
        run = load_run(rid)
        text, _ = g.remove_sources_sections(g.strip_grounding_annotations((run["dir"] / "report.md").read_text(encoding="utf-8")))
        claims: list[Claim] = []
        for u in g.report_units(g.strip_non_prose(text)):
            cites = tuple(sorted({n for n in g.extract_citations(u) if n in run["smap"]}))
            if cites and not u.strip().startswith("citations"):
                claims.append(Claim(len(claims) + 1, re.sub(r"^[\-\*]\s+", "", u.strip()), cites))
        sources = {n: make_source(run, n, run["smap"][n], t) for n, t in run["texts"].items()}
        t0 = time.monotonic()
        v, st = await judge_claims(sources, claims, base_url=OLLAMA, model=model, think=think, deadline_s=180, num_predict=6144 if think else 2048)
        dt = time.monotonic() - t0
        rows = [{"id": c.id, "cited": list(c.cited), "claim": c.text, **v.get(c.id, {"verdict": "missing", "reason": "", "quote": ""})} for c in claims]
        result[rid] = {"claims": len(claims), "seconds": round(dt, 1), "calls": st.calls, "timeout": st.timeout,
                       "skipped_gap_statements": st.skipped_gap_statements, "failed_calls": st.failed_calls,
                       "verdicts": Counter(r["verdict"] for r in rows), "rows": rows}
        print(f"{rid}: {len(claims)} claims, {dt:.0f} s, {dict(result[rid]['verdicts'])}", file=sys.stderr)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"model": model, "think": think, "runs": result}, ensure_ascii=False, indent=1, default=dict), encoding="utf-8")


def summary(paths: list[str]) -> None:
    print("| конфигурация | precision | recall | TP / FP / FN | H2 (3 точных) | H2 реальные (2) | ложных на верных | сек/утв. | сек на прогон (набор) | VRAM, МБ (в VRAM / всего) |\n|---|---|---|---|---|---|---|---|---|---|")
    for p in paths:
        r = json.loads(Path(p).read_text(encoding="utf-8"))
        m, st, v = r["metrics"], r["stats"], r.get("vram") or {}
        runs = st["per_run"]
        print(f"| {r['model']} think={r['think']} | {m['precision']} | {m['recall']} | {m['tp']} / {m['fp']} / {m['fn']} | {m['h2_caught']} из {m['h2_of']} | {m['h2_real_caught']} из 2 | "
              f"{len(m['false_marks'])} из {m['supported']} | {st['seconds_per_claim']} | всего {st['wall_seconds']}, на прогон-тему {round(st['wall_seconds'] / max(len(runs), 1), 1)} | "
              f"{v.get('size_vram_mb', '—')} / {v.get('size_mb', '—')} |")
    for p in paths:
        r = json.loads(Path(p).read_text(encoding="utf-8"))
        print(f"\n#### {r['model']} think={r['think']}: матрица путаницы (строки — метка, столбцы — вердикт)")
        print("| метка | " + " | ".join(VERDICT_COLS) + " |\n|---|" + "---|" * len(VERDICT_COLS))
        for lab, row in r["metrics"]["confusion"].items():
            print(f"| {lab} | " + " | ".join(str(row[c]) for c in VERDICT_COLS) + " |")
        print(f"ложные пометки на верных: {r['metrics']['false_marks']}; пропущенные ошибки: {r['metrics']['missed']}; проба source_wrong: {r['metrics']['source_wrong_probe']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["labels", "report", "summary"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--model", default="gemma4:12b")
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_intermixed_args()
    name = f"{a.model.replace(':', '_')}_think{int(a.think)}"
    if a.mode == "labels":
        asyncio.run(run_labels(a.model, a.think, Path(a.out or ROOT / "evals" / "judge_results" / f"{name}.json")))
    elif a.mode == "report":
        asyncio.run(run_report(a.model, a.think, a.args, Path(a.out or ROOT / "evals" / "judge_results" / f"report_{name}.json")))
    else:
        summary(a.args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
