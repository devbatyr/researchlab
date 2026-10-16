"""Render the final LLM messages (system + user) of every core call without calling an LLM (MP-04).

Two layers:

* pure helpers (combinations, trace parsing, env mapping, markdown output) - importable anywhere, unit-tested in
  ``telegram_bot/tests/test_prompt_render.py``;
* ``render_combo`` - runs the *patched* core (``gpt_researcher`` from ``/usr/src/app`` in the core image) with
  ``create_chat_completion`` replaced by a recorder. Prompt texts are never copied here: they come from the same
  functions production calls, so a change in the core or its patches changes the dump.

Profile/tone directives follow the bot path exactly: ``get_profile(profile, language, tone)`` ->
``ResearchRequest.to_gptr_payload`` -> ``headers`` -> ``GPTResearcher(headers=...)``.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date as _date
from datetime import datetime as _datetime
from datetime import timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from unittest import mock

REPO_ROOT = Path(os.environ.get("RESEARCHLAB_ROOT") or Path(__file__).resolve().parent.parent)
BOT_DIR = Path(os.environ.get("RESEARCHLAB_BOT_DIR") or REPO_ROOT / "telegram_bot")
CORE_DIR = Path(os.environ.get("RESEARCHLAB_CORE_DIR") or "/usr/src/app")

BASELINE_REPORT_TYPES = ("research_report", "detailed_report", "outline_report")
BASELINE_EXTRA_PROFILE = "systems"
BASELINE_EXTRA_REPORT_TYPE = "research_report"
PATCH_MARKER = "# researchlab-patch:patch_7a_report_gen_context_and_directives"

# Stub inputs. They only fill slots; they are not product text.
STUB_CONTEXT = (
    "Source: https://example.org/stub\n"
    "Title: stub\n"
    "Content: [STUB CONTEXT - the real run substitutes the compressed web context here]\n"
)
STUB_SUBTOPIC = "Stub subtopic 1 (the real run asks the LLM for up to MAX_SUBTOPICS subtopics)"
STUB_REPORT_BODY = "## Stub section\nStub body of the report (the real run passes the written report body here).\n"
STUB_SEARCH_RESULTS = [
    {"href": f"https://example.org/stub-{i}", "body": f"[STUB initial search result {i}]"} for i in range(1, 6)
]
DEFAULT_TOPICS = {
    "systems": "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms",
    "hardware": "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams",
    "local_ai": "Ollama GGUF quantization and KV cache memory footprint on a 12 GB VRAM GPU",
    "due_diligence": "Qdrant vs Weaviate vector database: licensing, maintenance status and production readiness",
    "general": "Raft consensus protocol: log replication, leader election and split-brain safety guarantees",
}
FALLBACK_TOPIC = DEFAULT_TOPICS["general"]


# ---------------------------------------------------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Combo:
    profile: str
    tone: str
    report_type: str

    @property
    def slug(self) -> str:
        return f"{self.profile}__{self.tone.lower()}__{self.report_type}"


def build_baseline_combos(
    recommended_tones: Mapping[str, str],
    all_tones: Sequence[str],
    report_types: Sequence[str] = BASELINE_REPORT_TYPES,
    extra_profile: str = BASELINE_EXTRA_PROFILE,
    extra_report_type: str = BASELINE_EXTRA_REPORT_TYPE,
) -> list[Combo]:
    """All profiles x recommended tone x report types, plus ``extra_profile`` x every tone x one report type."""
    combos = [Combo(p, tone, rt) for p, tone in recommended_tones.items() for rt in report_types]
    combos += [Combo(extra_profile, tone, extra_report_type) for tone in all_tones]
    seen: set[Combo] = set()
    unique = []
    for c in combos:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def parse_combo(spec: str) -> Combo:
    parts = spec.split(":")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"combo must look like profile:tone:report_type, got {spec!r}")
    return Combo(*parts)


def trace_contexts(trace: Mapping[str, Any]) -> list[str]:
    """``content.context`` of a trace.json as a list of strings (patch 10 stores a list, older traces a string)."""
    raw = (trace.get("content") or {}).get("context")
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw] if raw else []
    return [item for item in raw if isinstance(item, str) and item]


def pick_context(contexts: Sequence[str], index: int | None = None) -> str:
    """Context for the writer: explicit ``index``, else the only one, else the longest."""
    if not contexts:
        raise ValueError("trace has no content.context")
    if index is not None:
        return contexts[index]
    return contexts[0] if len(contexts) == 1 else max(contexts, key=len)


def camel_to_env(key: str) -> str:
    """``ollamaNumCtx`` -> ``OLLAMA_NUM_CTX`` (same mapping as templates/configmap.yaml keys)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", key).upper()


def env_from_config(config: Mapping[str, Any]) -> dict[str, str]:
    return {camel_to_env(k): str(v) for k, v in config.items()}


def context_budget_chars(env: Mapping[str, str]) -> int:
    """Same arithmetic as patch 7a."""
    num_ctx = int(env.get("OLLAMA_NUM_CTX", 32768))
    share = float(env.get("PROMPT_CONTEXT_SHARE", 0.5))
    chars_per_token = float(env.get("CHARS_PER_TOKEN", 3.0))
    return int(num_ctx * share * chars_per_token)


def requested_subqueries(user_message: str) -> int | None:
    m = re.search(r"Write (\d+) (?:google )?search queries", user_message)
    return int(m.group(1)) if m else None


def fence_for(text: str) -> str:
    """Backtick fence longer than any backtick run inside ``text``."""
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


@dataclass
class CallRecord:
    kind: str
    messages: list[dict[str, str]]
    params: dict[str, Any] = field(default_factory=dict)

    def chars(self, role: str) -> int:
        return sum(len(m["content"]) for m in self.messages if m["role"] == role)

    @property
    def total_chars(self) -> int:
        return sum(len(m["content"]) for m in self.messages)


@dataclass
class RenderResult:
    calls: list[CallRecord]
    report_instructions: str
    planned_subqueries: list[str]
    context_chars_in_prompt: int
    source_map: dict[int, str] = field(default_factory=dict)  # MP-20: n -> url as the core numbered the sources

    @property
    def requested_subqueries(self) -> int | None:
        for c in self.calls:
            if c.kind == "subqueries":
                user = next((m["content"] for m in c.messages if m["role"] == "user"), "")
                return requested_subqueries(user)
        return None

    def first(self, kind: str) -> CallRecord | None:
        return next((c for c in self.calls if c.kind == kind), None)


@dataclass
class DumpMeta:
    combo: Combo
    recommended_tone: str
    topic: str
    context_source: str
    context_chars: int
    image: str
    git: str
    date: str


def render_markdown(meta: DumpMeta, result: RenderResult) -> str:
    c = meta.combo
    tone_note = " (recommended for the profile)" if c.tone == meta.recommended_tone else ""
    report_call = result.first("report")
    lines = [
        f"# Prompt dump: {c.profile} / {c.tone} / {c.report_type}",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| profile | {c.profile} |",
        f"| tone | {c.tone}{tone_note} |",
        f"| report type | {c.report_type} |",
        f"| core image | {meta.image} |",
        f"| git | {meta.git} |",
        f"| date in prompts | {meta.date} |",
        f"| topic | {meta.topic} |",
        f"| context | {meta.context_source}, {meta.context_chars} chars "
        f"({result.context_chars_in_prompt} after the patch-7a budget) |",
        f"| report_instructions | {len(result.report_instructions)} chars |",
        f"| subqueries requested from the LLM | {result.requested_subqueries} |",
        f"| subqueries after the core filter (stub LLM answer; the original topic is added later by patch 4b) | "
        f"{len(result.planned_subqueries)} |",
        "",
        "## Calls",
        "",
        "| # | kind | system chars | user chars | total chars | temperature | model |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, call in enumerate(result.calls, 1):
        lines.append(
            f"| {i} | {call.kind} | {call.chars('system')} | {call.chars('user')} | {call.total_chars} | "
            f"{call.params.get('temperature', '-')} | {call.params.get('model', '-')} |"
        )
    if report_call is not None:
        overhead = report_call.chars("user") - result.context_chars_in_prompt
        lines += ["", f"Report user message without context: {overhead} chars.", ""]
    for i, call in enumerate(result.calls, 1):
        lines += ["", f"## {i}. {call.kind}", ""]
        for msg in call.messages:
            fence = fence_for(msg["content"])
            lines += [f"### {msg['role']} ({len(msg['content'])} chars)", "", f"{fence}text", msg["content"], fence, ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def render_index(label: str, image: str, git: str, rows: Sequence[tuple[Combo, RenderResult]]) -> str:
    lines = [
        f"# Prompt dumps: {label}",
        "",
        f"core image: {image}; git: {git}",
        "",
        "| combination | report_instructions | report user message | user without context | requested subqueries | file |",
        "|---|---|---|---|---|---|",
    ]
    for combo, res in rows:
        report = res.first("report") or res.first("subtopic_report")
        user = report.chars("user") if report else 0
        lines.append(
            f"| {combo.profile} / {combo.tone} / {combo.report_type} | {len(res.report_instructions)} | {user} | "
            f"{user - res.context_chars_in_prompt} | {res.requested_subqueries} | {combo.slug}.md |"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------------------------------
# Core-dependent part (runs inside the core image)
# ---------------------------------------------------------------------------------------------------------------------


def bootstrap_paths() -> None:
    """Put the bot package and the PATCHED core first on sys.path.

    The image also ships an unpatched ``gpt_researcher`` in site-packages; production gets the patched one only
    because uvicorn runs from /usr/src/app. A script run elsewhere would silently import the wrong copy.
    """
    for p in (BOT_DIR, CORE_DIR):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def assert_patched_core(module_file: str, report_generation_source: str) -> None:
    if not str(Path(module_file).resolve()).startswith(str(CORE_DIR.resolve())):
        raise RuntimeError(f"gpt_researcher is imported from {module_file}, expected {CORE_DIR}")
    if PATCH_MARKER not in report_generation_source:
        raise RuntimeError("gpt_researcher.actions.report_generation has no researchlab patches")


def build_payload(combo: Combo, topic: str, language: str = "english") -> dict[str, Any]:
    """The exact payload the bot sends to the core (runner.py: get_profile + to_gptr_payload)."""
    from app.domain.models import ResearchRequest
    from app.domain.profiles import get_profile

    req = ResearchRequest(
        user_id=0, chat_id=0, status_msg_id=0, query=topic, profile_id=combo.profile,
        report_type=combo.report_type, tone=combo.tone,
    )
    return req.to_gptr_payload(profile=get_profile(combo.profile, language=language, tone=combo.tone), language=language)


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[CallRecord] = []
        self.kind = ""

    def reply_for(self, kind: str, messages: list[dict[str, str]]) -> str:
        if kind.startswith("subqueries"):
            n = requested_subqueries(next(m["content"] for m in messages if m["role"] == "user")) or 3
            return json.dumps([f"stub query {i}" for i in range(1, n + 1)])
        if kind == "draft_titles":
            return "### Stub header 1\n### Stub header 2"
        return "STUB"

    async def create_chat_completion(self, messages, model=None, temperature=None, **kwargs):
        msgs = [{"role": m["role"], "content": m["content"]} for m in messages]
        self.calls.append(
            CallRecord(self.kind, msgs, {"model": model, "temperature": temperature, "max_tokens": kwargs.get("max_tokens")})
        )
        return self.reply_for(self.kind, msgs)


def _fixed_date_classes(iso: str):
    fixed = _datetime.fromisoformat(iso).replace(tzinfo=timezone.utc)

    class FixedDate(_date):
        @classmethod
        def today(cls):
            return cls(fixed.year, fixed.month, fixed.day)

    class FixedDatetime(_datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed if tz else fixed.replace(tzinfo=None)

    return FixedDate, FixedDatetime


async def render_combo(
    combo: Combo, topic: str, context: str, fixed_date: str | None = None, language: str = "english"
) -> RenderResult:
    """Run the patched core up to every LLM call of ``combo.report_type`` and record the messages."""
    bootstrap_paths()
    import gpt_researcher
    import gpt_researcher.actions.report_generation as rg_mod

    assert_patched_core(gpt_researcher.__file__, Path(rg_mod.__file__).read_text(encoding="utf-8"))

    from gpt_researcher import GPTResearcher
    from gpt_researcher.utils.enum import Tone
    from langchain_core.runnables import RunnableLambda

    payload = build_payload(combo, topic, language)
    headers = payload["headers"]
    tone = Tone[combo.tone]
    rec = _Recorder()
    source_registry: dict[str, int] = {}
    registry_var = getattr(rg_mod, "_SRC_FALLBACK", None)  # absent in cores before 0.3.13
    if registry_var is not None:
        registry_var.set(source_registry)
    patches = [
        mock.patch("gpt_researcher.actions.query_processing.create_chat_completion", rec.create_chat_completion),
        mock.patch("gpt_researcher.actions.report_generation.create_chat_completion", rec.create_chat_completion),
        mock.patch("gpt_researcher.skills.researcher.get_search_results", mock.AsyncMock(return_value=STUB_SEARCH_RESULTS)),
    ]

    def fake_get_llm(_provider, **llm_kwargs):
        def capture(prompt_value):
            msgs = [{"role": "system" if m.type == "system" else "user", "content": m.content}
                    for m in prompt_value.to_messages()]
            params = {k: llm_kwargs.get(k) for k in ("model", "temperature", "max_tokens")}
            rec.calls.append(CallRecord(rec.kind, msgs, params))
            return '{"subtopics": []}'

        return mock.Mock(llm=RunnableLambda(capture))

    patches.append(mock.patch("gpt_researcher.utils.llm.get_llm", fake_get_llm))
    if fixed_date:
        fd, fdt = _fixed_date_classes(fixed_date)
        patches += [mock.patch("gpt_researcher.prompts.date", fd), mock.patch("gpt_researcher.prompts.datetime", fdt)]

    def make(query: str, report_type: str, **extra: Any) -> Any:
        # Same arguments as backend/report_type/{basic,detailed}_report and websocket_manager.run_agent.
        return GPTResearcher(
            query=query, query_domains=[], report_type=report_type, report_source=payload["report_source"],
            tone=tone, config_path="default", websocket=None, headers=headers, **extra,
        )

    planned: list[str] = []
    with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
        for p in patches:
            stack.enter_context(p)

        detailed = combo.report_type == "detailed_report"
        main = make(topic, "research_report" if detailed else combo.report_type,
                    source_urls=[], document_urls=[])
        rec.kind = "subqueries"
        planned = await main.research_conductor.plan_research(topic)
        main.context = context

        if detailed:
            rec.kind = "subtopics"
            await main.get_subtopics()
            rec.kind = "introduction"
            await main.write_introduction()
            sub = make(STUB_SUBTOPIC, "subtopic_report", parent_query=topic, subtopics=[], visited_urls=set(),
                       agent=main.agent, role=main.role)
            rec.kind = "subqueries_subtopic"
            await sub.research_conductor.plan_research(STUB_SUBTOPIC)
            sub.context = context
            rec.kind = "draft_titles"
            await sub.get_draft_section_titles(STUB_SUBTOPIC)
            rec.kind = "subtopic_report"
            await sub.write_report([], [])
            rec.kind = "conclusion"
            await main.write_report_conclusion(STUB_REPORT_BODY)
        else:
            rec.kind = "report"
            await main.write_report()

    budget = context_budget_chars(os.environ)
    return RenderResult(
        calls=rec.calls,
        report_instructions=headers.get("report_instructions", ""),
        planned_subqueries=list(planned),
        context_chars_in_prompt=min(len(context), budget),
        source_map={n: url for url, n in source_registry.items()},
    )


def render_combo_sync(*args: Any, **kwargs: Any) -> RenderResult:
    return asyncio.run(render_combo(*args, **kwargs))
