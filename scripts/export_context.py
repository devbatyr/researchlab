#!/usr/bin/env python3
"""Save the writer context of a finished run as evals/contexts/<run_id>.json (wave 0, input of MP-01 replay).

Input: a run folder (outputs/YYYY-MM-DD/HH-MM_<topic>_<run_id>/ with report.md + trace.json) or a bare run_id.
Also rewrites evals/contexts/INDEX.md from the JSON files in that folder.

  scripts/export_context.py rjedodvf 7rqnwvhf
  scripts/export_context.py outputs/2026-10-15/10-55_..._7rqnwvhf --git f877b53
A file over 1 MiB is not written (exit 3) unless --allow-large is given.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = ROOT / "outputs"
CONTEXTS = ROOT / "evals" / "contexts"
VALUES = ROOT / "helm" / "researchlab" / "values.yaml"
MAX_BYTES = 1024 * 1024

# Baseline experiments of plans/01-wave-0-measurement.md: (topic, profile, report_type) -> E#
E2_TOPIC = "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms"
EXPERIMENTS = {
    ("DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers",
     "systems", "research_report"): "E1",
    (E2_TOPIC, "systems", "research_report"): "E2",
    ("Raft consensus protocol: log replication, leader election and split-brain safety guarantees",
     "systems", "research_report"): "E3",
    ("STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams",
     "hardware", "research_report"): "E4",
    (E2_TOPIC, "systems", "detailed_report"): "E5",
    ("PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees",
     "systems", "research_report"): "E6",
}


def parse_frontmatter(report_text: str) -> dict[str, str]:
    """Top-level `key: "value"` pairs of the YAML block the bot puts in report.md."""
    m = re.match(r"^---\n(.*?)\n---\n", report_text, flags=re.DOTALL)
    out: dict[str, str] = {}
    for line in (m.group(1) if m else "").splitlines():
        km = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if km and km.group(2):
            out[km.group(1)] = km.group(2).strip().strip('"')
    return out


def build_record(
    run_id: str,
    frontmatter: Mapping[str, str],
    trace: Mapping[str, Any],
    core_image: str,
    bot_image: str,
    git: str,
    report_path: str = "",
) -> dict[str, Any]:
    content = trace.get("content") or {}
    return {
        "run_id": run_id,
        "topic": frontmatter.get("query") or content.get("query") or "",
        "profile": frontmatter.get("profile", ""),
        "tone": frontmatter.get("tone", ""),
        "report_type": frontmatter.get("report_type", ""),
        "core_image": core_image,
        "bot_image": bot_image,
        "git": git,
        "created_at": frontmatter.get("date", ""),
        "context": content.get("context"),
        "llm_calls": content.get("llm_calls") or [],
        "sources": content.get("sources") or [],
        "report_path": report_path,
    }


def context_chars(context: Any) -> int:
    if isinstance(context, str):
        return len(context)
    if isinstance(context, list):
        return sum(len(c) for c in context if isinstance(c, str))
    return 0


def experiment_of(record: Mapping[str, Any]) -> str:
    return EXPERIMENTS.get((record.get("topic", ""), record.get("profile", ""), record.get("report_type", "")), "-")


def render_index(records: list[Mapping[str, Any]]) -> str:
    rows = sorted(records, key=lambda r: (experiment_of(r) == "-", experiment_of(r), r.get("created_at", "")))
    lines = [
        "# Contexts of baseline runs", "",
        "Written by `scripts/export_context.py`; `context` is `content.context` of `trace.json` as it was.", "",
        "| run_id | E# | profile / tone / type | context chars | llm_calls | report |", "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['run_id']} | {experiment_of(r)} | {r.get('profile')} / {r.get('tone')} / {r.get('report_type')} | "
            f"{context_chars(r.get('context'))} | {len(r.get('llm_calls') or [])} | `{r.get('report_path', '')}` |"
        )
    return "\n".join(lines) + "\n"


def find_run_dir(arg: str, outputs: Path = OUTPUTS) -> Path:
    p = Path(arg)
    if p.is_dir():
        return p
    hits = sorted(outputs.glob(f"*/*_{arg}"))
    if len(hits) != 1:
        raise FileNotFoundError(f"run folder for {arg!r}: {len(hits)} matches under {outputs}")
    return hits[0]


def image_refs(values_path: Path = VALUES) -> tuple[str, str]:
    import yaml

    v = yaml.safe_load(values_path.read_text(encoding="utf-8"))
    reg = v["image"]["registry"]
    core, bot = v["gptResearcher"]["image"], v["telegramBot"]["image"]
    return f"{reg}/{core['repository']}:{core['tag']}", f"{reg}/{bot['repository']}:{bot['tag']}"


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="run folder or run_id")
    ap.add_argument("--out", default=str(CONTEXTS))
    ap.add_argument("--git", help="code version to record (default: git HEAD)")
    ap.add_argument("--core-image")
    ap.add_argument("--bot-image")
    ap.add_argument("--allow-large", action="store_true", help="write files over 1 MiB too")
    args = ap.parse_args()

    core_default, bot_default = image_refs()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rc = 0
    for arg in args.runs:
        run_dir = find_run_dir(arg)
        run_id = run_dir.name.rsplit("_", 1)[-1]
        report = run_dir / "report.md"
        trace = json.loads((run_dir / "trace.json").read_text(encoding="utf-8"))
        rec = build_record(
            run_id, parse_frontmatter(report.read_text(encoding="utf-8")), trace,
            args.core_image or core_default, args.bot_image or bot_default, args.git or git_head(),
            report_path=str(report.resolve().relative_to(ROOT)) if report.resolve().is_relative_to(ROOT) else str(report),
        )
        data = json.dumps(rec, ensure_ascii=False, indent=1)
        size = len(data.encode("utf-8"))
        if size > MAX_BYTES and not args.allow_large:
            print(f"{run_id}: {size} bytes > 1 MiB, not written (use --allow-large)", file=sys.stderr)
            rc = 3
            continue
        (out / f"{run_id}.json").write_text(data + "\n", encoding="utf-8")
        print(f"{run_id}: {size} bytes, context {context_chars(rec['context'])} chars, {len(rec['llm_calls'])} llm_calls")

    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(out.glob("*.json"))]
    (out / "INDEX.md").write_text(render_index(records), encoding="utf-8")
    return rc


if __name__ == "__main__":
    sys.exit(main())
