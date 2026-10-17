#!/usr/bin/env python3
"""2.2: the context builder of the core, old code against new, on the contexts of saved runs (offline: no writer, no network, no Ollama).

The recordings in outputs/search_cache/<run_id>/ hold the search answers and the pages, not the chunks that the embedding filter picked
(that step needs Ollama). The input here is the context the writer got, `content.context` of the run's trace.json (the chunks that survived
the builder of core 0.3.23): both builders are run on it with the profile tiers of the run, so a difference is the effect of the new rules on
the same chunks. Chunks the old builder dropped (budget, old versions, junk) are not in the input.

  scripts/context_replay_eval.py [--old-rev REV] RUN_ID [RUN_ID ...]      # RUN_ID: folder suffix in outputs/*/*_<run_id>
"""

from __future__ import annotations

import argparse
import glob
import importlib.util
import json
import re
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
sys.path.insert(0, str(ROOT / "telegram_bot"))

from app.domain.profiles import get_profile  # noqa: E402


def load_new() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("rc_new", EXT / "researchlab_context.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rc_new"] = mod
    spec.loader.exec_module(mod)
    return mod


def load_old(rev: str) -> types.ModuleType:
    src = subprocess.run(["git", "show", f"{rev}:scripts/core_ext/researchlab_context.py"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    mod = types.ModuleType("rc_old")
    sys.modules["rc_old"] = mod
    exec(compile(src, f"researchlab_context@{rev}", "exec"), mod.__dict__)
    return mod


def headers_of(text: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for m in re.finditer(r"(?m)^\[(\d+)\] Source: (\S+) \| Tier: ([^|\n]*) \| Type: ([a-z-]+)[^|\n]*(?: \| Version: ([^|\n]*?))?\s*$", text):
        out[m.group(2)] = {"n": m.group(1), "tier": m.group(3).strip(), "type": m.group(4), "version": (m.group(5) or "").strip()}
    return out


def run_one(rid: str, old: types.ModuleType, new: types.ModuleType) -> dict:
    d = Path(glob.glob(str(ROOT / "outputs" / "*" / f"*_{rid}"))[0])
    content = json.loads((d / "trace.json").read_text(encoding="utf-8")).get("content") or {}
    fm = re.search(r"(?m)^profile:\s*\"?(\w+)", (d / "report.md").read_text(encoding="utf-8"))
    profile = get_profile(fm.group(1) if fm else "systems")
    tiers = {k: profile[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}
    ctx = "\n\n".join(c for c in (content.get("context") or []) if isinstance(c, str))
    res = {}
    for name, mod in (("old", old), ("new", new)):
        r = mod.build_context(ctx, tiers, {}, 49152, 4, "replay", "research_report", mod.RunTypes() if hasattr(mod, "RunTypes") else {})
        text = r["text"]
        hd = headers_of(text)
        weak_urls = [u for u, h in hd.items() if h["type"] in ("mailing-list", "article")]
        order = list(hd)
        flags = [hd[u]["type"] in ("mailing-list", "article") for u in order]
        res[name] = {"text": text, "headers": hd, "chunks": r["stats"]["after"]["chunks"], "urls": r["stats"]["after"]["urls"],
                     "old_versions_dropped": [x["url"] for x in r["dropped_old_versions"]], "weak_urls": weak_urls,
                     "weak_position": ("last" if flags == sorted(flags) else "not last") if weak_urls else "-"}
    changes = []
    for u in sorted(set(res["old"]["headers"]) | set(res["new"]["headers"])):
        a, b = res["old"]["headers"].get(u), res["new"]["headers"].get(u)
        if a is None:
            changes.append(f"+{u}")
        elif b is None:
            changes.append(f"-{u}  (was {a['tier']}/{a['type']}/{a['version'] or '-'})")
        elif (a["type"], a["version"], a["tier"]) != (b["type"], b["version"], b["tier"]):
            changes.append(f"~{u}  {a['type']}/{a['version'] or '-'} -> {b['type']}/{b['version'] or '-'}")
    return {"run": rid, "res": res, "changes": changes}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--old-rev", default="HEAD")
    a = ap.parse_args()
    old, new = load_old(a.old_rev), load_new()
    results = [run_one(r, old, new) for r in a.runs]
    print("| прогон | чанков / URL старый | чанков / URL новый | old_versions: старый → новый | weak в контексте (позиция): старый → новый | что изменилось по URL |\n|---|---|---|---|---|---|")
    for r in results:
        o, n = r["res"]["old"], r["res"]["new"]
        print(f"| {r['run']} | {o['chunks']} / {o['urls']} | {n['chunks']} / {n['urls']} | {len(o['old_versions_dropped'])} → {len(n['old_versions_dropped'])} | "
              f"{len(o['weak_urls'])} ({o['weak_position']}) → {len(n['weak_urls'])} ({n['weak_position']}) | {'; '.join(r['changes']) or '—'} |")
    for r in results:
        o, n = r["res"]["old"], r["res"]["new"]
        print(f"\n{r['run']}: «Water Mark» old {'Water Mark' in o['text']} / new {'Water Mark' in n['text']}; "
              f"PDF Intel (cdrdv2-public.intel.com) old {'cdrdv2-public.intel.com' in o['text']} / new {'cdrdv2-public.intel.com' in n['text']}; "
              f"pgsql message-id: old {[o['headers'][u]['type'] for u in o['headers'] if 'postgresql.org/message-id' in u]} / new {[n['headers'][u]['type'] for u in n['headers'] if 'postgresql.org/message-id' in u]}")
        print("  dropped old versions (new):", n["old_versions_dropped"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
