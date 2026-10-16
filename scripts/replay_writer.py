#!/usr/bin/env python3
"""Replay the writer offline on saved contexts (MP-01): same input, different prompt variants, no search noise.

  scripts/replay_writer.py --variants evals/variants/wave0-acceptance.yaml \\
      --contexts evals/contexts/okiaxwca.json evals/contexts/xyjv5v55.json --repeats 1 --label try1

For every context x variant x repeat:
  1. render the final writer messages with prompt_render.render_combo inside the variant's core image (the patched
     core, the variant's profiles; no prompt text is copied here);
  2. POST them to Ollama /api/chat with the options ChatOllama sends in production (num_ctx, temperature; no
     num_predict - ChatOllama ignores max_tokens; no `think` unless the variant sets it), stream=false (--stream: true, like prod);
  3. post-process with the bot's own functions (quality check, truncation detector, grounding validator,
     sources section) and score the result with score_report.py.
Only the `report` call of research_report is replayed; detailed_report is not supported in wave 0.
Output: outputs/replay/<label>/<run_id>__<variant>__k<i>/{report.md,meta.json} and outputs/replay/<label>/SUMMARY.md.

Variant file (evals/variants/<name>.yaml):
  variants:
    - label: prod
      core_image: localhost:5000/researchlab/gpt-researcher:0.3.7   # default: tag from helm values.yaml
      bot_ref: null          # git ref or folder with profiles (a telegram_bot-like tree); default: current checkout
      temperature: null      # default: temperature of the report call recorded in the context file (prod value)
      think: unset           # unset (field not sent, like prod) | false | true
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prompt_render as pr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPLAY_DIR = ROOT / "outputs" / "replay"
THINK_VALUES = ("unset", "false", "true")
SUPPORTED_TYPES = ("research_report",)
C_SCRIPTS, C_BOT, C_CTX, C_OUT = "/work/scripts", "/work/telegram_bot", "/ctx", "/out"


# ---- pure logic -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Variant:
    label: str
    core_image: str | None = None
    bot_ref: str | None = None
    temperature: float | None = None
    think: str = "unset"


@dataclass(frozen=True)
class Job:
    run_id: str
    variant: Variant
    repeat: int

    @property
    def slug(self) -> str:
        return f"{self.run_id}__{self.variant.label}__k{self.repeat}"


def parse_variants(data: dict[str, Any]) -> list[Variant]:
    raw = data.get("variants") if isinstance(data, dict) else None
    if not raw:
        raise ValueError("variants file has no `variants:` list")
    out, seen = [], set()
    for item in raw:
        label = str(item.get("label", "")).strip()
        if not label or not re.fullmatch(r"[\w.\-]+", label):
            raise ValueError(f"variant label must be a non-empty word, got {item.get('label')!r}")
        if label in seen:
            raise ValueError(f"duplicate variant label {label!r}")
        seen.add(label)
        think = str(item.get("think", "unset")).lower()
        if think not in THINK_VALUES:
            raise ValueError(f"variant {label}: think must be one of {THINK_VALUES}, got {item.get('think')!r}")
        temp = item.get("temperature")
        if temp is not None and not isinstance(temp, (int, float)):
            raise ValueError(f"variant {label}: temperature must be a number or null")
        out.append(Variant(label, item.get("core_image"), item.get("bot_ref"),
                           None if temp is None else float(temp), think))
    return out


def build_matrix(run_ids: list[str], variants: list[Variant], repeats: int) -> list[Job]:
    if repeats < 1:
        raise ValueError("repeats must be >= 1")
    return [Job(r, v, k) for r in run_ids for v in variants for k in range(1, repeats + 1)]


def check_supported(record: dict[str, Any]) -> None:
    if record.get("report_type") not in SUPPORTED_TYPES:
        raise ValueError(f"{record.get('run_id')}: report_type {record.get('report_type')!r} не поддерживается "
                         "в волне 0 (только research_report)")


def pick_report_call(llm_calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((c for c in llm_calls or [] if c.get("kind") == "report"), None)


def effective_temperature(variant: Variant, report_call: dict[str, Any] | None, fallback: float = 0.35) -> float:
    if variant.temperature is not None:
        return variant.temperature
    if report_call and isinstance(report_call.get("temperature"), (int, float)):
        return float(report_call["temperature"])
    return fallback


def build_ollama_request(model: str, messages: list[dict[str, str]], num_ctx: int, temperature: float,
                         think: str, stream: bool = False) -> dict[str, Any]:
    """Body of POST /api/chat. Mirrors ChatOllama 0.2.3 + ollama client (exclude_none): options hold only the
    non-None values (num_ctx, temperature); `think` is sent only when the variant sets it. With stream=True the
    body also carries `"tools": []`, which the production client sends (3.12 of the wave 0 journal)."""
    if think not in THINK_VALUES:
        raise ValueError(f"think must be one of {THINK_VALUES}")
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        "stream": stream,
        "options": {"num_ctx": num_ctx, "temperature": temperature},
    }
    if stream:
        body["tools"] = []
    if think != "unset":
        body["think"] = think == "true"
    return body


def parse_ollama_response(resp: dict[str, Any]) -> dict[str, Any]:
    msg = resp.get("message") or {}
    return {
        "content": msg.get("content") or "",
        "thinking_chars": len(msg.get("thinking") or ""),
        "prompt_eval_count": resp.get("prompt_eval_count"),
        "eval_count": resp.get("eval_count"),
        "ollama_total_s": round(resp["total_duration"] / 1e9, 1) if resp.get("total_duration") else None,
    }


def assemble_stream(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """Join NDJSON chunks of a streamed /api/chat answer into the shape of parse_ollama_response.

    content and thinking are concatenated separately; the counters come from the final chunk (done=true)."""
    content = "".join((c.get("message") or {}).get("content") or "" for c in chunks)
    thinking = "".join((c.get("message") or {}).get("thinking") or "" for c in chunks)
    final = next((c for c in reversed(chunks) if c.get("done")), {})
    return {
        "content": content,
        "thinking_chars": len(thinking),
        "prompt_eval_count": final.get("prompt_eval_count"),
        "eval_count": final.get("eval_count"),
        "ollama_total_s": round(final["total_duration"] / 1e9, 1) if final.get("total_duration") else None,
    }


def context_text(record: dict[str, Any]) -> str:
    return pr.pick_context(pr.trace_contexts({"content": {"context": record.get("context")}}))


def source_lines(context: str) -> list[str]:
    """Same extraction as runner.py when the trace has no sources: `Source:` lines of the context."""
    found = {m.strip() for m in re.findall(r"^Source:\s*([^\n\r]+)", context, re.M) if m.strip()}
    return sorted(found)


def is_git_ref(ref: str | None) -> bool:
    return bool(ref) and not Path(ref).expanduser().is_dir()


def _yes_no(flag: bool | None) -> str:
    return "-" if flag is None else ("да" if flag else "нет")


def _mean_sd(vals: list[float]) -> str:
    vals = [v for v in vals if isinstance(v, (int, float))]
    if not vals:
        return "-"
    sd = statistics.pstdev(vals) if len(vals) > 1 else 0.0
    return f"{statistics.mean(vals):.1f} ± {sd:.1f} (min {min(vals):g}, max {max(vals):g}, n={len(vals)})"


ROW_FIELDS = ("prompt_chars", "prompt_eval_count", "eval_count", "thinking_chars", "duration_s", "report_chars",
              "ungrounded", "must_mention_pct", "nc_patterns", "off_topic_sections")


def render_summary(label: str, metas: list[dict[str, Any]], total_s: float | None = None) -> str:
    lines = [f"# Replay {label}", ""]
    if total_s is not None:
        mode = "stream=true" if metas and metas[0].get("stream") else "stream=false"
        lines += [f"Матрица: {len(metas)} вызовов ({mode}), общее время {total_s / 60:.1f} мин.", ""]
    lines += [
        "| E# | run_id | вариант | k | prompt, симв. | prompt_eval_count | eval_count | thinking, симв. | с | отчёт, симв. | "
        "truncated | пометки валидатора | must_mention % | нарушения (шаблонов) | off_topic | ## Conclusion |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for m in metas:
        lines.append(
            f"| {m.get('experiment', '-')} | {m['run_id']} | {m['variant']} | {m['repeat']} | {m['prompt_chars']} | "
            f"{m['prompt_eval_count']} | {m['eval_count']} | {m['thinking_chars']} | {m['duration_s']} | "
            f"{m['report_chars']} | {m['truncated']} | {m['ungrounded']} | {m['must_mention_pct']} | "
            f"{m['nc_patterns']} | {m['off_topic_sections']} | {_yes_no(m.get('has_conclusion'))} |"
        )
    lines += ["", "## Сводка по вариантам (среднее ± разброс)", ""]
    for variant in sorted({m["variant"] for m in metas}):
        group = [m for m in metas if m["variant"] == variant]
        lines += [f"### {variant} (think={group[0]['think']}, n={len(group)})", "",
                  "| метрика | значение |", "|---|---|"]
        for f in ROW_FIELDS:
            lines.append(f"| {f} | {_mean_sd([m[f] for m in group])} |")
        lines.append(f"| truncated (шт.) | {sum(1 for m in group if m['truncated'])} из {len(group)} |")
        empty = sum(1 for m in group if m.get("empty_content", m.get("report_chars") == 0))
        with_conclusion = sum(1 for m in group if m.get("has_conclusion"))
        lines.append(f"| есть `## Conclusion` | {with_conclusion} из {len(group)} |")
        lines.append(f"| вырожденных | {sum(1 for m in group if m.get('degenerate'))} из {len(group)} |")
        if any("cited_n" in m for m in group):
            lines.append(f"| процитировано разных [n] | {_mean_sd([m.get('cited_n') for m in group])} |")
            lines.append(f"| несуществующих [n] (сумма) | {sum(len(m.get('invalid_n') or []) for m in group)} |")
            lines.append(f"| модельный список источников до удаления | {sum(1 for m in group if m.get('model_refs_present'))} из {len(group)} |")
            lines.append(f"| ровно один раздел источников в итоге | {sum(1 for m in group if m.get('has_references'))} из {len(group)} |")
            lines.append(f"| авторы/годы в сыром тексте (сумма) | {sum(m.get('author_year_raw') or 0 for m in group)} |")
        lines.append(f"| повторов | {sum(1 for m in group if m.get('retry'))} из {len(group)} |")
        lines.append(f"| пустых content | {empty} из {len(group)} ({100 * empty / len(group):.1f} %) |")
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


# ---- sub-queries (--kind subqueries, phase 3) -----------------------------------------------------------------------

OPERATOR_RE = re.compile(r"(?i:\b(?:site|intitle|inurl|filetype|intext):)|\b(?:OR|AND)\b|(?:^|\s)-\w|[()\"'\u201c\u201d]")
STOP_JACCARD = 0.8


def parse_queries(text: str) -> list[str]:
    """The list of strings the sub-query prompt asks for; tolerant to text around it."""
    m = re.search(r"\[.*\]", text, re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [q.strip() for q in re.findall(r'"([^"\n]+)"', text) if q.strip()]


def query_stats(queries: list[str]) -> dict[str, Any]:
    """Words per query, queries with quotes/operators, near-duplicates inside the set (word-set Jaccard >= 0.8)."""
    words = [len(q.split()) for q in queries]
    sets = [set(re.findall(r"\w+", q.lower())) for q in queries]
    repeats = 0
    for i, cur in enumerate(sets):
        for prev in sets[:i]:
            union = cur | prev
            if union and len(cur & prev) / len(union) >= STOP_JACCARD:
                repeats += 1
                break
    return {"n": len(queries), "words": words, "with_operators": sum(1 for q in queries if OPERATOR_RE.search(q)),
            "repeats": repeats}


def render_subqueries_summary(label: str, metas: list[dict[str, Any]], total_s: float | None = None) -> str:
    lines = [f"# Sub-queries replay {label}", ""]
    if total_s is not None:
        lines += [f"Матрица: {len(metas)} вызовов, общее время {total_s / 60:.1f} мин.", ""]
    lines += ["## Сводка по вариантам", "",
              "| вариант | наборов | запросов | слов в запросе (среднее) | слов (максимум) | с кавычками/операторами | повторов внутри набора |",
              "|---|---|---|---|---|---|---|"]
    for variant in sorted({m["variant"] for m in metas}):
        g = [m for m in metas if m["variant"] == variant]
        words = [w for m in g for w in m["stats"]["words"]]
        n = sum(m["stats"]["n"] for m in g)
        ops = sum(m["stats"]["with_operators"] for m in g)
        rep = sum(m["stats"]["repeats"] for m in g)
        if not n:
            lines.append(f"| {variant} | {len(g)} | 0 | - | - | - | - |")
            continue
        lines.append(f"| {variant} | {len(g)} | {n} | {statistics.mean(words):.1f} | {max(words)} | "
                     f"{ops} из {n} ({100 * ops / n:.0f} %) | {rep} из {n} ({100 * rep / n:.0f} %) |")
    lines += ["", "## Наборы запросов", ""]
    for m in metas:
        lines.append(f"### {m['experiment']} {m['run_id']} / {m['variant']} / k{m['repeat']}")
        lines += [f"- {q}" for q in m["queries"]] or ["- (пусто)"]
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


# ---- side effects: docker, Ollama, bot code, DB ----------------------------------------------------------------------


def active_runs() -> list[str]:
    """run_ids with status running in the cluster database (GPU is shared with live runs)."""
    cmd = ["kubectl", "-n", "researchlab", "exec", "researchlab-postgres-0", "--", "psql", "-U", "researchlab",
           "-d", "researchlab", "-tA", "-c", "select run_id from runs where status='running'"]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return [x for x in out.split() if x]


def wait_for_idle(max_wait_s: float, poll_s: float = 30.0) -> None:
    deadline = time.monotonic() + max_wait_s
    while True:
        running = active_runs()
        if not running:
            return
        if time.monotonic() > deadline:
            raise RuntimeError(f"в runs всё ещё есть активные прогоны: {running}")
        print(f"в runs идёт прогон {running}, жду {poll_s:.0f} с…", file=sys.stderr)
        time.sleep(poll_s)


def materialize_bot(ref: str | None, cache: Path) -> Path:
    """Folder with the bot tree for a variant: current checkout, a given folder, or `git archive <ref>`."""
    if ref is None:
        return ROOT / "telegram_bot"
    p = Path(ref).expanduser()
    if p.is_dir():
        return (p / "telegram_bot") if (p / "telegram_bot" / "app").is_dir() else p
    dest = cache / re.sub(r"[^\w.\-]", "_", ref)
    if not dest.exists():
        dest.mkdir(parents=True)
        tar = subprocess.run(["git", "archive", ref, "telegram_bot"], cwd=ROOT, capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(dest)], input=tar, check=True)
    return dest / "telegram_bot"


DOC_START_RE = re.compile(r"^Source: ", re.M)


def trim_context(text: str, limit: int | None) -> str:
    """Cut the context to `limit` chars on a document boundary (documents start with a `Source:` line).

    Whole documents are kept while they fit; if not even the first one fits, it is cut at `limit`.
    """
    if limit is None or len(text) <= limit:
        return text
    starts = [m.start() for m in DOC_START_RE.finditer(text)] + [len(text)]
    end = 0
    for nxt in starts[1:]:
        if nxt > limit:
            break
        end = nxt
    return text[:end].rstrip("\n") if end else text[:limit]


def has_conclusion(report: str) -> bool:
    return bool(re.search(r"(?im)^#{1,6}\s+(?:\d+[.)]\s*)?Conclusions?\b", report))


def render_in_image(variant: Variant, records: list[dict[str, Any]], bot_dir: Path, work: Path,
                    values: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """One docker run per variant: render the report messages of all contexts with the patched core."""
    ctx_dir = work / "ctx"
    ctx_dir.mkdir(parents=True, exist_ok=True)
    for r in records:
        (ctx_dir / f"{r['run_id']}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    out_dir = work / "out"
    out_dir.mkdir(exist_ok=True)
    image = variant.core_image or _dp().image_ref(values)
    env = pr.env_from_config(values["config"])
    env.update({"OPENAI_API_KEY": "dummy", "TAVILY_API_KEY": "dummy"})
    cmd = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-w", "/tmp",
           "-v", f"{ROOT / 'scripts'}:{C_SCRIPTS}:ro", "-v", f"{bot_dir}:{C_BOT}:ro",
           "-v", f"{ctx_dir}:{C_CTX}:ro", "-v", f"{out_dir}:{C_OUT}", "-e", "RESEARCHLAB_ROOT=/work"]
    for k, v in env.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += ["--entrypoint", "python", image, f"{C_SCRIPTS}/replay_writer.py", "--render-in-image"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"render failed for variant {variant.label} ({image}):\n{res.stderr[-2000:]}")
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in out_dir.glob("*.json")}


def _dp():
    import dump_prompts

    return dump_prompts


def render_main_in_image() -> int:
    """Runs inside the core image: /ctx/*.json -> /out/<run_id>.json with the report messages."""
    pr.bootstrap_paths()
    for path in sorted(Path(C_CTX).glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        combo = pr.Combo(rec["profile"], rec["tone"], rec["report_type"])
        day = (rec.get("created_at") or "")[:10] or None
        res = pr.render_combo_sync(combo, rec["topic"], context_text(rec), fixed_date=day)
        call = res.first("report")
        if call is None:
            print(f"{rec['run_id']}: no report call rendered", file=sys.stderr)
            return 2
        out = {"messages": call.messages, "params": call.params, "report_instructions_chars": len(res.report_instructions),
               "context_chars_in_prompt": res.context_chars_in_prompt,
               "source_map": {str(n): url for n, url in res.source_map.items()}}  # MP-20, from the core's own numbering
        sub = res.first("subqueries")
        if sub is not None:  # --kind subqueries replays this call
            out["subqueries"] = {"messages": sub.messages, "params": sub.params}
        (Path(C_OUT) / f"{rec['run_id']}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return 0


def call_ollama(base_url: str, body: dict[str, Any], timeout_s: float = 1800) -> dict[str, Any]:
    req = urllib.request.Request(base_url.rstrip("/") + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 - fixed LAN endpoint from values.yaml
        return json.loads(resp.read().decode("utf-8"))


# ---- degenerate-loop guard (R-1.1) ----------------------------------------------------------------------------------
# The block between the two markers is a verbatim copy of patch 13a of scripts/patch_server_utils.py
# (test_degenerate.py compares the texts), so the replay cuts and repeats exactly where the core does.
# --- begin copy of core patch 13a ---
_DEGEN_HARD_CAP = 35000
_DEGEN_RE = re.compile(r"(.{1,20}?)\1+", re.S)
_DEGEN_BLOCK_MAX_LINES = 4
_DEGEN_BLOCK_REPEATS = 6
_DEGEN_BLOCK_MIN_CHARS = 20


def _repeated_lines_cut(text):
    """Start of the second copy of a block of 1-4 lines repeated back to back >= 6 times, or None.

    A block counts only with >= 20 chars other than whitespace and |:-= in its distinct lines (table rules, empty
    cells and a short line repeated many times do not).
    Lines inside ``` fences are not compared.
    """
    lines, starts, pos, fenced = [], [], 0, False
    for line in text.split("\n"):
        starts.append(pos)
        pos += len(line) + 1
        if line.lstrip().startswith("```"):
            fenced = not fenced
            lines.append(None)
        else:
            lines.append(None if fenced else line.rstrip())
    n = len(lines)
    for i in range(n):
        if lines[i] is None:
            continue
        for k in range(1, _DEGEN_BLOCK_MAX_LINES + 1):
            block = lines[i:i + k]
            if len(block) < k or None in block or i + k * _DEGEN_BLOCK_REPEATS > n:
                break
            solid = [c for c in "".join(dict.fromkeys(block)) if not c.isspace() and c not in "|:-="]
            if len(solid) < _DEGEN_BLOCK_MIN_CHARS:
                continue
            if all(lines[i + j * k:i + (j + 1) * k] == block for j in range(1, _DEGEN_BLOCK_REPEATS)):
                return starts[i + k]
    return None


def degenerate_cut(text, min_span=500, min_span_multiline=2000, hard_cap=_DEGEN_HARD_CAP):
    """Position where a degenerate tail starts, or None.

    Rule 1: one short unit (1-20 chars) repeated back to back over >= min_span chars (>= min_span_multiline if the
    unit contains a newline, so repeated code or table rows do not trip it).
    Rule 2: a block of 1-4 lines repeated back to back >= 6 times (see _repeated_lines_cut).
    Rule 3: an answer longer than hard_cap.
    """
    found = []
    for m in _DEGEN_RE.finditer(text):
        unit = m.group(1)
        if not unit.strip():
            continue
        need = min_span_multiline if "\n" in unit else min_span
        if m.end() - m.start() >= need:
            found.append(m.start())
            break
    block = _repeated_lines_cut(text)
    if block is not None:
        found.append(block)
    if found:
        return min(found)
    if len(text) > hard_cap:
        return hard_cap
    return None
# --- end copy of core patch 13a ---

DEGEN_CHECK_STEP = 200  # chars of new answer between two checks (core: stream_response in patch 2b)


def check_stream_tail(response: str, checked: int) -> tuple[int | None, int]:
    """Core's per-chunk check: (cut position or None, new `checked`). The whole answer is checked, not a tail window:
    a block of 4 long lines repeated 6 times does not fit into 4000 chars. Mirrors stream_response of patch 2b."""
    if len(response) > _DEGEN_HARD_CAP:
        return _DEGEN_HARD_CAP, checked
    if len(response) - checked < DEGEN_CHECK_STEP:
        return None, checked
    return degenerate_cut(response), len(response)


def call_ollama_stream(base_url: str, body: dict[str, Any], timeout_s: float = 1800, detect: bool = False) -> dict[str, Any]:
    """Streamed /api/chat. With detect=True the stream is dropped as soon as the tail degenerates (like the core)."""
    req = urllib.request.Request(base_url.rstrip("/") + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    chunks: list[dict[str, Any]] = []
    response, checked, cut = "", 0, None
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 - fixed LAN endpoint from values.yaml
        for line in resp:
            line = line.strip()
            if not line:
                continue
            chunk = json.loads(line.decode("utf-8"))
            chunks.append(chunk)
            if detect:
                response += (chunk.get("message") or {}).get("content") or ""
                cut, checked = check_stream_tail(response, checked)
                if cut is not None:
                    break  # leaving the with-block closes the connection and stops the generation
    out = assemble_stream(chunks)
    out["degenerate_at"] = cut
    if cut is not None and out["eval_count"] is None:  # aborted: no final chunk, one chunk is about one token
        out["eval_count"] = sum(1 for c in chunks if (c.get("message") or {}).get("content") or (c.get("message") or {}).get("thinking"))
    return out


def run_attempt(base_url: str, body: dict[str, Any], stream: bool) -> dict[str, Any]:
    if stream:
        return call_ollama_stream(base_url, body, detect=True)
    parsed = parse_ollama_response(call_ollama(base_url, body))
    parsed["degenerate_at"] = degenerate_cut(parsed["content"])
    return parsed


def generate_with_guard(base_url: str, body: dict[str, Any], stream: bool, retry: bool = True,
                        attempt=run_attempt) -> dict[str, Any]:
    """The core's logic of patch 2b: cut a degenerate tail, repeat once with think=false (also for empty content)."""
    first = attempt(base_url, body, stream)
    cut = first["degenerate_at"]
    degenerate = cut is not None
    content = first["content"][:cut].rstrip() if degenerate else first["content"]
    reason = "degenerate_loop" if degenerate else ("empty_content" if not content.strip() else None)
    out = {**first, "content": content, "degenerate": degenerate, "retry": False, "retry_reason": None,
           "retry_degenerate": False, "first_eval_count": first["eval_count"],
           "degenerate_excerpt": first["content"][cut:cut + 400] if degenerate else None}
    if reason and retry:
        second = attempt(base_url, {**body, "think": False}, stream)
        out.update(retry=True, retry_reason=reason, eval_count=(first["eval_count"] or 0) + (second["eval_count"] or 0))
        cut2 = second["degenerate_at"]
        if cut2 is None:
            out["content"] = second["content"]
        else:
            cleaned = second["content"][:cut2].rstrip()
            out["retry_degenerate"] = True
            out["content"] = cleaned if len(cleaned) >= len(content) else content
    return out


AUTHOR_YEAR_RES = (
    re.compile(r"\((?:[A-Z][A-Za-z'\u2019\-]+)(?: (?:and|&) [A-Z][A-Za-z'\u2019\-]+)?(?: et al\.)?,? (?:19|20)\d{2}[a-z]?\)"),
    re.compile(r"\bet al\."),
    re.compile(r"\[(?:[A-Z][A-Za-z'\u2019\-]+)(?: et al\.)?,? (?:19|20)\d{2}[a-z]?\]"),
    re.compile(r"(?m)^[-*\s]*[A-Z][a-z]+, [A-Z]\.(?: [A-Z]\.)? \((?:19|20)\d{2}"),  # APA reference line
)


def count_author_year(text: str) -> int:
    """Author/year citations in the style the model must not use: (Smith, 2023), et al., [Smith 2023], APA lines."""
    return sum(len(rx.findall(text)) for rx in AUTHOR_YEAR_RES)


def postprocess(report: str, context: str, record: dict[str, Any], source_map: dict[Any, str] | None = None) -> dict[str, Any]:
    """The bot's own functions, in the order runner.py applies them (MP-20: with a source map the model's sources
    section is removed first and `## References` is built from the map at the end)."""
    for p in (ROOT / "telegram_bot",):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    from app.domain.grounding import (
        analyze_citations,
        annotate_report_with_grounding,
        append_references,
        count_sources_sections,
        ensure_sources_section,
        extract_citations,
        remove_sources_sections,
        verify_grounding,
    )
    from app.services.quality import check_report_quality, check_report_truncated

    smap = {int(k): v for k, v in (source_map or {}).items()}
    ok, err = check_report_quality(report, min_chars=500)
    body, removed = (remove_sources_sections(report) if smap else (report, 0))
    truncated, reasons = check_report_truncated(body)
    chunks = pr.trace_contexts({"content": {"context": record.get("context")}})
    grounding = verify_grounding(body, chunks)
    final = body
    if grounding.ungrounded_facts or truncated:
        final = annotate_report_with_grounding(body, grounding.ungrounded_facts, 0, truncated, reasons)
    if smap:
        final = append_references(final, smap)
        cit = analyze_citations(body, smap)
    else:
        final = ensure_sources_section(final, record.get("sources") or source_lines(context))
        cit = {"cited": sorted(set(extract_citations(body))), "invalid": []}
    return {"final": final, "has_conclusion": has_conclusion(report), "quality_ok": ok, "quality_error": err,
            "truncated": truncated, "truncation_reasons": reasons, "grounding_rate": grounding.grounding_rate,
            "ungrounded": len(grounding.ungrounded_facts), "cited_n": len(cit["cited"]), "invalid_n": cit["invalid"],
            "model_refs_removed": removed > 0, "model_refs_present": count_sources_sections(report) > 0,
            "has_references": count_sources_sections(final) == 1, "source_map_size": len(smap),
            "author_year_raw": count_author_year(report)}


def score(report_path: Path, topic: str) -> dict[str, Any]:
    import score_report as sc

    gpath = sc.find_golden(topic)
    if gpath is None:
        return {"must_mention_pct": None, "nc_patterns": None, "off_topic_sections": None, "golden": None}
    res = sc.score_report(report_path, sc.load_golden(gpath))
    return {"must_mention_pct": res["must_mention"]["percent"], "nc_patterns": res["must_not_claim"]["patterns_hit"],
            "off_topic_sections": res["off_topic"]["sections"], "golden": Path(gpath).name,
            "must_mention_missing": res["must_mention"]["missing"],
            "violations": [h["why"] for h in res["must_not_claim"]["hits"]]}


# ---- main -----------------------------------------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--render-in-image", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--variants")
    ap.add_argument("--contexts", nargs="+")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--label", default=time.strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--out", default=str(REPLAY_DIR))
    ap.add_argument("--ollama-url", help="default: ollamaBaseUrl from helm values.yaml")
    ap.add_argument("--wait-minutes", type=float, default=60.0, help="how long to wait for running runs to finish")
    ap.add_argument("--skip-run-check", action="store_true")
    ap.add_argument("--context-chars", type=int, metavar="N",
                    help="cut every context to N chars on a document boundary (thin-context check of MP-32)")
    ap.add_argument("--kind", choices=("report", "subqueries"), default="report",
                    help="which call to replay: the report writer (default) or the sub-query call (phase 3)")
    ap.add_argument("--no-retry", action="store_true",
                    help="detect a degenerate or empty answer and clean it, but do not repeat the call (raw frequency)")
    ap.add_argument("--stream", action="store_true",
                    help="stream=true like production: answer assembled from chunks, counters from the final chunk")
    args = ap.parse_args()
    if args.render_in_image:
        return render_main_in_image()
    if not args.variants or not args.contexts:
        ap.error("--variants and --contexts are required")

    variants = parse_variants(yaml.safe_load(Path(args.variants).read_text(encoding="utf-8")))
    records = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.contexts]
    for rec in records:
        check_supported(rec)
        if args.context_chars:
            full = context_text(rec)
            rec["context"] = [trim_context(full, args.context_chars)]
            rec["context_chars_full"] = len(full)
    jobs = build_matrix([r["run_id"] for r in records], variants, args.repeats)
    by_id = {r["run_id"]: r for r in records}

    if not args.skip_run_check:
        wait_for_idle(args.wait_minutes * 60)

    values = _dp().load_values()
    base_url = args.ollama_url or values["config"]["ollamaBaseUrl"]
    out_root = Path(args.out) / args.label
    out_root.mkdir(parents=True, exist_ok=True)
    cache = out_root / ".bot-cache"
    t_start = time.monotonic()

    rendered: dict[str, dict[str, dict[str, Any]]] = {}
    for v in variants:
        bot_dir = materialize_bot(v.bot_ref, cache)
        rendered[v.label] = render_in_image(v, records, bot_dir, out_root / f".render-{v.label}", values)
        print(f"rendered variant {v.label}: {len(rendered[v.label])} contexts", file=sys.stderr)

    if args.kind == "subqueries":
        metas = []
        for job in jobs:
            rec, v = by_id[job.run_id], job.variant
            sub = rendered[v.label][job.run_id].get("subqueries")
            if sub is None:
                raise RuntimeError(f"{job.slug}: no sub-query call rendered")
            if not args.skip_run_check:
                wait_for_idle(args.wait_minutes * 60)
            temperature = effective_temperature(v, {"temperature": sub["params"].get("temperature")}, fallback=0.6)
            model = sub["params"].get("model") or values["config"]["strategicLlmModel"]
            num_ctx = int(values["config"]["ollamaNumCtx"])
            body = build_ollama_request(model, sub["messages"], num_ctx, temperature, v.think, stream=True)
            t0 = time.monotonic()
            parsed = call_ollama_stream(base_url, body)
            queries = parse_queries(parsed["content"])
            run_dir = out_root / job.slug
            run_dir.mkdir(exist_ok=True)
            meta = {"run_id": job.run_id, "experiment": _exp(rec), "variant": v.label, "repeat": job.repeat, "think": v.think,
                    "model": model, "temperature": temperature, "queries": queries, "stats": query_stats(queries),
                    "prompt_chars": sum(len(m["content"]) for m in sub["messages"]),
                    "prompt_eval_count": parsed["prompt_eval_count"], "eval_count": parsed["eval_count"],
                    "duration_s": round(time.monotonic() - t0, 1), "raw": parsed["content"]}
            (run_dir / "queries.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            metas.append(meta)
            print(f"{job.slug}: {meta['duration_s']}s, {len(queries)} queries", file=sys.stderr)
        total = time.monotonic() - t_start
        (out_root / "SUMMARY.md").write_text(render_subqueries_summary(args.label, metas, total), encoding="utf-8")
        print(f"-> {out_root / 'SUMMARY.md'} ({total / 60:.1f} мин)")
        return 0

    metas = []
    for job in jobs:
        rec, v = by_id[job.run_id], job.variant
        r = rendered[v.label][job.run_id]
        orig = pick_report_call(rec.get("llm_calls")) or {}
        model = orig.get("model") or values["config"]["smartLlmModel"]
        num_ctx = int(orig.get("num_ctx") or values["config"]["ollamaNumCtx"])
        temperature = effective_temperature(v, orig, fallback=0.35)
        body = build_ollama_request(model, r["messages"], num_ctx, temperature, v.think, stream=args.stream)
        if not args.skip_run_check:
            wait_for_idle(args.wait_minutes * 60)  # a live run may have started since the last call
        t0 = time.monotonic()
        parsed = generate_with_guard(base_url, body, args.stream, retry=not args.no_retry)
        duration = round(time.monotonic() - t0, 1)

        run_dir = out_root / job.slug
        run_dir.mkdir(exist_ok=True)
        post = postprocess(parsed["content"], context_text(rec), rec, r.get("source_map"))
        (run_dir / "report_raw.md").write_text(parsed["content"], encoding="utf-8")  # before the bot's postprocessing
        (run_dir / "report.md").write_text(post["final"], encoding="utf-8")
        sc = score(run_dir / "report.md", rec["topic"])
        meta = {
            "run_id": job.run_id, "experiment": _exp(rec), "variant": v.label, "repeat": job.repeat, "think": v.think,
            "model": model, "num_ctx": num_ctx, "temperature": temperature, "stream": args.stream,
            "empty_content": not parsed["content"].strip(),
            "degenerate": parsed["degenerate"], "retry": parsed["retry"], "retry_reason": parsed["retry_reason"],
            "retry_degenerate": parsed["retry_degenerate"], "first_eval_count": parsed["first_eval_count"],
            "degenerate_excerpt": parsed["degenerate_excerpt"],
            "cited_n": post["cited_n"], "invalid_n": post["invalid_n"], "model_refs_removed": post["model_refs_removed"],
            "model_refs_present": post["model_refs_present"], "has_references": post["has_references"],
            "source_map_size": post["source_map_size"], "author_year_raw": post["author_year_raw"],
            "prompt_chars": sum(len(m["content"]) for m in r["messages"]),
            "system_chars": sum(len(m["content"]) for m in r["messages"] if m["role"] == "system"),
            "report_instructions_chars": r["report_instructions_chars"],
            "prompt_eval_count": parsed["prompt_eval_count"], "eval_count": parsed["eval_count"],
            "thinking_chars": parsed["thinking_chars"], "duration_s": duration, "ollama_total_s": parsed["ollama_total_s"],
            "report_chars": len(parsed["content"].strip()), "truncated": post["truncated"],
            "has_conclusion": post["has_conclusion"], "context_chars_limit": args.context_chars,
            "context_chars": len(context_text(rec)), "context_chars_in_prompt": r.get("context_chars_in_prompt"),
            "truncation_reasons": post["truncation_reasons"], "quality_ok": post["quality_ok"],
            "grounding_rate": post["grounding_rate"], "ungrounded": post["ungrounded"],
            "original": {"prompt_chars": orig.get("prompt_chars"), "prompt_eval_count": orig.get("prompt_eval_count"),
                         "eval_count": orig.get("eval_count"), "temperature": orig.get("temperature")},
            **sc,
        }
        (run_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        metas.append(meta)
        print(f"{job.slug}: {duration}s, prompt_eval_count={meta['prompt_eval_count']} eval_count={meta['eval_count']}",
              file=sys.stderr)

    total = time.monotonic() - t_start
    (out_root / "SUMMARY.md").write_text(render_summary(args.label, metas, total), encoding="utf-8")
    print(f"-> {out_root / 'SUMMARY.md'} ({total / 60:.1f} мин)")
    return 0


def _exp(rec: dict[str, Any]) -> str:
    import export_context

    return export_context.experiment_of(rec)


if __name__ == "__main__":
    sys.exit(main())
