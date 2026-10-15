#!/usr/bin/env python3
"""Dump the final LLM prompts per profile/tone/report-type combination (MP-04). The LLM is never called.

Host mode (default): runs this script inside the core image tag from helm/researchlab/values.yaml with scripts/ and
telegram_bot/ mounted, the ConfigMap keys from values.yaml as env, and writes outputs/prompt-dumps/<label>/*.md.
Pod mode: ``kubectl exec ... python scripts/dump_prompts.py --in-image ...`` (the pod already has the env).

Examples:
  scripts/dump_prompts.py --label baseline --baseline
  scripts/dump_prompts.py --label try --combo systems:Analytical:research_report --trace outputs/<run>/trace.json
  scripts/dump_prompts.py --label no-knobs --baseline --unset MAX_ITERATIONS --unset TEMPERATURE
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prompt_render as pr  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
VALUES_PATH = REPO_ROOT / "helm" / "researchlab" / "values.yaml"
DUMPS_DIR = REPO_ROOT / "outputs" / "prompt-dumps"
C_SCRIPTS, C_BOT, C_OUT, C_TRACE = "/work/scripts", "/work/telegram_bot", "/out", "/work/trace.json"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True, help="output folder name under outputs/prompt-dumps/")
    p.add_argument("--baseline", action="store_true", help="all profiles x recommended tone x 3 report types "
                   "+ systems x 4 tones x research_report")
    p.add_argument("--combo", action="append", default=[], help="profile:tone:report_type (repeatable)")
    p.add_argument("--topic", help="topic text (default: a fixed example per profile)")
    p.add_argument("--trace", help="trace.json whose content.context replaces the stub context")
    p.add_argument("--trace-index", type=int, help="which item of content.context to use (default: the longest)")
    p.add_argument("--date", help="freeze the date inside prompts (YYYY-MM-DD) to make dumps diffable across days")
    p.add_argument("--unset", action="append", default=[], help="drop a ConfigMap key from the env (to compare dumps)")
    p.add_argument("--image", help="full image reference (default: registry/repository:tag from values.yaml)")
    p.add_argument("--in-image", action="store_true", help="already inside the core image/pod: render directly")
    p.add_argument("--out", help="output directory (in-image mode; host mode uses outputs/prompt-dumps/<label>)")
    return p.parse_args(argv)


def load_values() -> dict:
    import yaml

    return yaml.safe_load(VALUES_PATH.read_text(encoding="utf-8"))


def image_ref(values: dict) -> str:
    img = values["gptResearcher"]["image"]
    return f"{values['image']['registry']}/{img['repository']}:{img['tag']}"


def git_state() -> str:
    def run(*cmd: str) -> str:
        return subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()

    try:
        dirty = " (dirty: uncommitted changes)" if run("git", "status", "--porcelain", "--untracked-files=no") else ""
        return f"{run('git', 'rev-parse', '--short', 'HEAD')}{dirty}"
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def host_main(args: argparse.Namespace) -> int:
    values = load_values()
    image = args.image or image_ref(values)
    env = pr.env_from_config(values["config"])
    for key in args.unset:
        env.pop(key, None)
    env.update({"OPENAI_API_KEY": "dummy", "TAVILY_API_KEY": "dummy"})

    out_dir = DUMPS_DIR / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-w", "/tmp",
           "-v", f"{REPO_ROOT / 'scripts'}:{C_SCRIPTS}:ro", "-v", f"{REPO_ROOT / 'telegram_bot'}:{C_BOT}:ro",
           "-v", f"{out_dir}:{C_OUT}", "-e", "RESEARCHLAB_ROOT=/work", "-e", f"PROMPT_DUMP_GIT={git_state()}",
           "-e", f"PROMPT_DUMP_IMAGE={image}"]
    for k, v in env.items():
        cmd += ["-e", f"{k}={v}"]
    inner = ["--label", args.label, "--in-image", "--out", C_OUT]
    if args.baseline:
        inner.append("--baseline")
    for c in args.combo:
        inner += ["--combo", c]
    for opt in ("topic", "date"):
        if getattr(args, opt):
            inner += [f"--{opt}", getattr(args, opt)]
    if args.trace:
        cmd += ["-v", f"{Path(args.trace).resolve()}:{C_TRACE}:ro"]
        inner += ["--trace", C_TRACE]
        if args.trace_index is not None:
            inner += ["--trace-index", str(args.trace_index)]
    cmd += ["--entrypoint", "python", image, f"{C_SCRIPTS}/dump_prompts.py", *inner]
    code = subprocess.run(cmd).returncode
    if code == 0:
        print(f"-> {out_dir}")
    return code


def inner_main(args: argparse.Namespace) -> int:
    from app.domain.profiles import PROFILE_ORDER, VALID_TONES, get_profile  # after bootstrap_paths()

    recommended = {pid: get_profile(pid)["recommended_tone"] for pid in PROFILE_ORDER}
    combos = pr.build_baseline_combos(recommended, VALID_TONES) if args.baseline else []
    combos += [c for c in map(pr.parse_combo, args.combo) if c not in combos]
    if not combos:
        print("nothing to render: pass --baseline and/or --combo", file=sys.stderr)
        return 2

    context, context_source = pr.STUB_CONTEXT, "stub"
    if args.trace:
        trace = json.loads(Path(args.trace).read_text(encoding="utf-8"))
        context = pr.pick_context(pr.trace_contexts(trace), args.trace_index)
        context_source = f"trace.json (index {args.trace_index if args.trace_index is not None else 'longest'})"

    out_dir = Path(args.out or DUMPS_DIR / args.label)
    out_dir.mkdir(parents=True, exist_ok=True)
    image = os.environ.get("PROMPT_DUMP_IMAGE", "unknown")
    git = os.environ.get("PROMPT_DUMP_GIT", "unknown")
    rows = []
    for combo in combos:
        topic = args.topic or pr.DEFAULT_TOPICS.get(combo.profile, pr.FALLBACK_TOPIC)
        result = pr.render_combo_sync(combo, topic, context, fixed_date=args.date)
        meta = pr.DumpMeta(combo, recommended.get(combo.profile, ""), topic, context_source, len(context), image, git,
                           args.date or "run date")
        (out_dir / f"{combo.slug}.md").write_text(pr.render_markdown(meta, result), encoding="utf-8")
        rows.append((combo, result))
        print(f"{combo.slug}: report_instructions={len(result.report_instructions)} "
              f"requested_subqueries={result.requested_subqueries}")
    (out_dir / "INDEX.md").write_text(pr.render_index(args.label, image, git, rows), encoding="utf-8")
    print(f"{len(rows)} dumps written")
    return 0


def main() -> int:
    args = parse_args()
    if args.in_image:
        pr.bootstrap_paths()
        return inner_main(args)
    return host_main(args)


if __name__ == "__main__":
    sys.exit(main())
