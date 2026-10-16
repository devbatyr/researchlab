"""MP-03: bot side of the LLM call trace (quality fields, banner) and the core-side recorder from the patch script.

The recorder lives inside scripts/patch_server_utils.py (a string applied to the core image). Its code is extracted
with ast and executed here against a tiny langchain_core stub, so response_metadata parsing is tested without the image.
"""

import ast
import asyncio
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.services.quality import add_prompt_truncation_banner, extract_llm_stats
from app.services.runner import ResearchRunner

FIXTURES = Path(__file__).parent / "fixtures" / "traces"
ROOT = Path(__file__).resolve().parents[2]


def _trace(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# ---- bot: quality fields -------------------------------------------------------------------------------------------


def test_max_prompt_tokens_ignores_missing_counts_and_flags_no_risk():
    stats = extract_llm_stats(_trace("trace_llm_calls.json"), num_ctx=32768)
    assert stats == {"max_prompt_tokens": 19800, "prompt_truncation_risk": False, "llm_retries": 0}


def test_truncation_risk_boundary_is_num_ctx_minus_1024():
    near = _trace("trace_llm_calls_near_limit.json")  # 31744 == 32768 - 1024
    assert extract_llm_stats(near, 32768) == {"max_prompt_tokens": 31744, "prompt_truncation_risk": True, "llm_retries": 0}
    assert extract_llm_stats(near, 32769)["prompt_truncation_risk"] is False


@pytest.mark.parametrize(
    "trace",
    [
        json.loads((FIXTURES / "trace_summary.json").read_text(encoding="utf-8")),  # old core, no llm_calls
        {"content": {"llm_calls": []}},
        {"content": {"llm_calls": [{"kind": "report"}, {"prompt_eval_count": None}, {"prompt_eval_count": True}]}},
        {"content": {"llm_calls": "garbage"}},
        {"content": None},
        {},
        None,
    ],
)
def test_no_usable_llm_calls_gives_no_fields(trace):
    assert extract_llm_stats(trace, 32768) == {}


def test_llm_retries_are_counted_without_prompt_counts_and_without_banner_fields():
    calls = [
        {"kind": "report", "prompt_eval_count": 100, "retry_reason": None},
        {"kind": "report", "prompt_eval_count": 100, "retry_reason": "empty_content"},
        {"kind": "subqueries", "retry_reason": "empty_content"},
        "garbage",
    ]
    assert extract_llm_stats({"content": {"llm_calls": calls}}, 32768) == {
        "max_prompt_tokens": 100,
        "prompt_truncation_risk": False,
        "llm_retries": 2,
    }
    assert extract_llm_stats({"content": {"llm_calls": calls[2:3]}}, 32768) == {"llm_retries": 1}


def test_banner_follows_existing_banner_style():
    out = add_prompt_truncation_banner("# Report\n", 31744, 32768)
    assert out.startswith("> ⚠️ **Warning: Prompt near context limit.**")
    assert "31744 tokens of 32768" in out
    assert out.endswith("\n\n# Report\n")
    with_fact_banner = add_prompt_truncation_banner("> ⚠️ **Fact check:** 1 values\n\n# R\n", 31744, 32768)
    assert with_fact_banner.splitlines()[1].startswith("> ⚠️ **Fact check:**")


def _runner_for(tmp_path, trace):
    report = tmp_path / "task_report.md"
    report.write_text("# T\n\n## 1. Body\n\nText.\n\n## Conclusion\n\nDone.\n", encoding="utf-8")
    trace_file = tmp_path / "task_trace.json"
    trace_file.write_text(json.dumps(trace), encoding="utf-8")

    class Client:
        async def run(self, payload, on_event):
            return {"md": str(report), "json": str(trace_file)}

    settings = Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20)
    return ResearchRunner(settings=settings, gptr_client=Client())


async def _run(runner):
    from app.domain.models import ResearchRequest

    async def noop(_):
        pass

    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="io_uring")
    return await runner.run_task(req=req, on_progress=noop, on_queue_update=noop)


async def test_runner_records_prompt_stats_and_banner_on_risk(tmp_path):
    res = await _run(_runner_for(tmp_path, _trace("trace_llm_calls_near_limit.json")))
    assert res.success
    assert res.quality["max_prompt_tokens"] == 31744
    assert res.quality["prompt_truncation_risk"] is True
    assert "Warning: Prompt near context limit" in res.report_content


async def test_runner_without_risk_has_fields_but_no_banner(tmp_path):
    res = await _run(_runner_for(tmp_path, _trace("trace_llm_calls.json")))
    assert res.quality["max_prompt_tokens"] == 19800
    assert res.quality["prompt_truncation_risk"] is False
    assert "Prompt near context limit" not in res.report_content


async def test_runner_old_trace_without_llm_calls_adds_nothing(tmp_path):
    res = await _run(_runner_for(tmp_path, _trace("trace_summary.json")))
    assert res.success
    assert "max_prompt_tokens" not in res.quality
    assert "prompt_truncation_risk" not in res.quality


# ---- core: recorder code from the patch script ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def core():
    """Exec the helper block that patch 11a injects into llm_provider/generic/base.py."""
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    code = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "base_new_11a":
            code = ast.literal_eval(node.value)
    assert code, "patch 11a not found in scripts/patch_server_utils.py"
    code = code.rsplit("class GenericLLMProvider:", 1)[0]

    class BaseCallbackHandler:
        pass

    stub_cb = types.ModuleType("langchain_core.callbacks")
    stub_cb.BaseCallbackHandler = BaseCallbackHandler  # type: ignore[attr-defined]
    saved = {k: sys.modules.get(k) for k in ("langchain_core", "langchain_core.callbacks")}
    sys.modules["langchain_core"] = types.ModuleType("langchain_core")
    sys.modules["langchain_core.callbacks"] = stub_cb
    ns: dict = {}
    try:
        exec(compile(code, "patch_11a", "exec"), ns)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return SimpleNamespace(**ns)


def _llm_end(text, meta):
    gen = SimpleNamespace(message=SimpleNamespace(response_metadata=meta), text=text)
    return SimpleNamespace(generations=[[gen]])


def _msgs(*contents):
    return [[SimpleNamespace(content=c) for c in contents]]


def _handler(core):
    return core._TraceCallback("report", SimpleNamespace(model="gemma4:12b", temperature=0.35, num_ctx=32768))


def test_core_parses_plain_response_metadata(core):
    h = _handler(core)
    h.on_chat_model_start({}, _msgs("sys", "user text"), invocation_params={"think": False})
    h.on_llm_end(_llm_end("answer", {"prompt_eval_count": 120, "eval_count": 30, "done": True}))
    (rec,) = h.records
    assert rec["kind"] == "report" and rec["model"] == "gemma4:12b"
    assert rec["prompt_chars"] == len("sys") + len("user text") and rec["response_chars"] == 6
    assert (rec["prompt_eval_count"], rec["eval_count"]) == (120, 30)
    assert rec["think"] is False and rec["temperature"] == 0.35 and rec["num_ctx"] == 32768
    assert rec["started_at"].endswith("+00:00") and rec["duration_s"] >= 0 and "error" not in rec


def test_core_parses_streaming_metadata_from_aggregated_last_chunk(core):
    # a streamed message is the sum of chunks; only the final chunk carries the counters
    h = _handler(core)
    h.on_chat_model_start({}, _msgs("hello"), invocation_params={})
    h.on_llm_end(_llm_end("streamed answer", {"model": "gemma4:12b", "done": True, "prompt_eval_count": 22, "eval_count": 36}))
    assert (h.records[0]["prompt_eval_count"], h.records[0]["eval_count"]) == (22, 36)
    assert h.records[0]["think"] is None


def test_core_tolerates_missing_fields(core):
    h = _handler(core)
    h.on_chat_model_start({}, _msgs("x"))
    h.on_llm_end(SimpleNamespace(generations=[]))  # no generations at all
    h.on_chat_model_start({}, _msgs("x"))
    h.on_llm_end(_llm_end("t", {}))  # no counters
    assert h.records[0]["response_chars"] == 0 and h.records[0]["prompt_eval_count"] is None
    assert h.records[1]["prompt_eval_count"] is None and h.records[1]["eval_count"] is None


def test_core_records_errors_and_ignores_end_without_start(core):
    h = _handler(core)
    h.on_llm_end(_llm_end("orphan", {}))
    assert h.records == []
    h.on_chat_model_start({}, _msgs("x"))
    h.on_llm_error(RuntimeError("boom"))
    assert "boom" in h.records[0]["error"]


def test_core_kind_by_report_type(core):
    assert core.kind_by_report_type((), {"report_type": "subtopic_report"}) == "subtopic_report"
    assert core.kind_by_report_type((), {"report_type": "research_report"}) == "report"
    assert core.kind_by_report_type(("q", "c", "r", "subtopic_report"), {}) == "subtopic_report"
    assert core.kind_by_report_type((), {}) == "report"


def test_core_decorator_sets_kind_and_flushes_to_sink_without_failing_the_call(core):
    class Sink:
        def __init__(self, fail=False):
            self.calls, self.fail = [], fail

        async def send_json(self, data):
            if self.fail:
                raise RuntimeError("disk full")
            self.calls += data["llm_calls"]

    seen = {}

    @core.llm_kind("subtopics")
    async def work():
        seen["kind"] = core._LLM_KIND.get()
        h = _handler(core)
        h.kind = core._LLM_KIND.get()
        core._TRACE_HANDLERS.get().append(h)
        h.on_chat_model_start({}, _msgs("p"))
        h.on_llm_end(_llm_end("r", {"prompt_eval_count": 5}))
        return "result"

    async def scenario(sink):
        core._TRACE_SINK.set(sink)
        return await work()

    ok = Sink()
    assert asyncio.run(scenario(ok)) == "result"
    assert seen["kind"] == "subtopics" and core._LLM_KIND.get() == "other"
    assert [c["kind"] for c in ok.calls] == ["subtopics"]
    assert asyncio.run(scenario(Sink(fail=True))) == "result"  # tracing failure must not break the run


def test_core_records_retry_reason_and_think(core):
    h = _handler(core)
    h.on_chat_model_start({}, _msgs("p"), invocation_params={"think": False})
    h.on_llm_end(_llm_end("", {"eval_count": 9}))
    token = core._RETRY_REASON.set("empty_content")
    try:
        h.on_chat_model_start({}, _msgs("p"), invocation_params={"think": False})
    finally:
        core._RETRY_REASON.reset(token)
    h.on_llm_end(_llm_end("OK", {"eval_count": 3}))
    first, second = h.records
    assert (first["think"], first["retry_reason"]) == (False, None)
    assert (second["think"], second["retry_reason"]) == (False, "empty_content")


# ---- core: patch 2b (think + retry on empty content) ---------------------------------------------------------------


class _FakeChatOllama:
    """Stands in for langchain_ollama.ChatOllama; `replies` are consumed one per call, `calls` records kwargs."""

    def __init__(self, replies, core):
        self.replies, self.calls, self.core = list(replies), [], core
        self.stream_completed: list[bool] = []

    def _next(self, kwargs):
        self.calls.append({**kwargs, "_retry": self.core._RETRY_REASON.get()})
        return self.replies.pop(0)

    async def ainvoke(self, messages, **kwargs):
        return SimpleNamespace(content=self._next(kwargs))

    async def astream(self, messages, **kwargs):
        text = self._next(kwargs)
        done = False
        try:
            for i in range(0, max(len(text), 1), 100):  # 100-char chunks, like a real token stream
                yield SimpleNamespace(content=text[i:i + 100])
            done = True
        finally:
            self.stream_completed.append(done)  # False: the consumer dropped the stream early


def _detector_code() -> str:
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "base_new_13a":
            return ast.literal_eval(node.value).rsplit("def _check_pkg", 1)[0]
    raise AssertionError("patch 13a not found in scripts/patch_server_utils.py")


@pytest.fixture(scope="module")
def provider(core):
    """Exec patch 2b's replacement methods inside a class, with ChatOllama stubbed."""
    import os as _os

    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    code = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "base_new_2b":
            code = ast.literal_eval(node.value)
    assert code, "patch 2b not found in scripts/patch_server_utils.py"
    stub = types.ModuleType("langchain_ollama")
    stub.ChatOllama = _FakeChatOllama  # type: ignore[attr-defined]
    saved = sys.modules.get("langchain_ollama")
    sys.modules["langchain_ollama"] = stub
    ns = {"os": _os, "_RETRY_REASON": core._RETRY_REASON}
    exec(compile(_detector_code(), "patch_13a", "exec"), ns)  # degenerate_cut, _DEGEN_HARD_CAP (patch 13a)
    exec(compile("class P:\n    def __init__(self, llm):\n        self.llm = llm\n        self.sent = []\n"
                 "    async def _send_output(self, text, ws):\n        self.sent.append(text)\n" + code, "patch_2b", "exec"), ns)
    yield ns["P"]
    if saved is None:
        sys.modules.pop("langchain_ollama", None)
    else:
        sys.modules["langchain_ollama"] = saved


def _P(provider, core, replies):
    return provider(_FakeChatOllama(replies, core))


def test_2b_detects_ollama_by_class_also_behind_a_binding(provider, core):
    assert _P(provider, core, [])._is_ollama() is True
    bound = SimpleNamespace(bound=_FakeChatOllama([], core), kwargs={})  # RunnableBinding from llm.with_config(...)
    assert provider(bound)._is_ollama() is True
    assert provider(SimpleNamespace(bound=SimpleNamespace()))._is_ollama() is False
    assert provider(object())._is_ollama() is False


@pytest.mark.parametrize("env,expected", [(None, False), ("false", False), ("FALSE", False), ("true", True), ("1", True)])
@pytest.mark.parametrize("stream", [False, True])
def test_2b_passes_think_from_env_to_ainvoke_and_astream(provider, core, monkeypatch, env, expected, stream):
    if env is None:
        monkeypatch.delenv("OLLAMA_THINK", raising=False)
    else:
        monkeypatch.setenv("OLLAMA_THINK", env)
    p = _P(provider, core, ["text"])
    assert asyncio.run(p.get_chat_response([], stream)) == "text"
    assert [c["think"] for c in p.llm.calls] == [expected]


def test_2b_does_not_add_think_for_other_providers(provider, core):
    class Other:
        calls: list = []

        async def ainvoke(self, messages, **kwargs):
            Other.calls.append(kwargs)
            return SimpleNamespace(content="x")

    assert asyncio.run(provider(Other()).get_chat_response([], False)) == "x"
    assert Other.calls == [{}]


@pytest.mark.parametrize("stream", [False, True])
def test_2b_retries_once_with_think_false_on_empty_content(provider, core, monkeypatch, stream):
    monkeypatch.setenv("OLLAMA_THINK", "true")
    p = _P(provider, core, ["  \n", "answer"])
    assert asyncio.run(p.get_chat_response([], stream, websocket=object() if stream else None)) == "answer"
    first, second = p.llm.calls
    assert (first["think"], first["_retry"]) == (True, None)
    assert (second["think"], second["_retry"]) == (False, "empty_content")
    assert core._RETRY_REASON.get() is None
    if stream:
        assert p.sent[-1] == "answer"


@pytest.mark.parametrize("stream", [False, True])
def test_2b_retries_only_once_and_not_on_normal_content(provider, core, stream):
    twice_empty = _P(provider, core, ["", ""])
    assert asyncio.run(twice_empty.get_chat_response([], stream)) == ""
    assert len(twice_empty.llm.calls) == 2
    normal = _P(provider, core, ["fine"])
    asyncio.run(normal.get_chat_response([], stream))
    assert len(normal.llm.calls) == 1


# ---- core: patch 2b degenerate-loop guard (R-1.1) -----------------------------------------------------------------

LOOP = "gfd" * 400  # 1200 chars of one repeated unit
GOOD = "## Heading\n\n" + "\n".join(f"A normal paragraph number {i} about the ring buffer." for i in range(8)) + "\n"


@pytest.mark.parametrize("stream", [False, True])
def test_2b_degenerate_answer_is_cut_and_repeated_once_with_think_false(provider, core, monkeypatch, stream):
    monkeypatch.setenv("OLLAMA_THINK", "true")
    p = _P(provider, core, [GOOD + LOOP, "clean answer"])
    assert asyncio.run(p.get_chat_response([], stream, websocket=object() if stream else None)) == "clean answer"
    first, second = p.llm.calls
    assert (first["think"], first["_retry"]) == (True, None)
    assert (second["think"], second["_retry"]) == (False, "degenerate_loop")
    assert core._RETRY_REASON.get() is None
    if stream:
        assert p.llm.stream_completed == [False]  # the loop was dropped mid-stream, the generation is stopped
        assert p.sent[-1] == "clean answer" and not any("gfd" * 50 in x for x in p.sent)  # at most a chunk of the loop leaks to the UI


@pytest.mark.parametrize("stream", [False, True])
def test_2b_both_attempts_degenerate_returns_the_longer_cleaned_text(provider, core, stream, caplog):
    short_first, longer_second = "Short start. ", "A longer and still useful beginning of the report. "
    p = _P(provider, core, [short_first + LOOP, longer_second + LOOP])
    with caplog.at_level("WARNING", logger="gpt_researcher"):
        out = asyncio.run(p.get_chat_response([], stream))
    assert out.startswith("A longer") and "gfd" * 5 not in out
    assert any("degenerate too" in r.message for r in caplog.records)
    assert len(p.llm.calls) == 2  # never a third call

    p = _P(provider, core, [longer_second + LOOP, short_first + LOOP])
    assert asyncio.run(p.get_chat_response([], stream)).startswith("A longer")  # the first one is longer: keep it


@pytest.mark.parametrize("stream", [False, True])
def test_2b_normal_answers_are_never_cut_or_repeated(provider, core, stream):
    table = "| Parameter | A | B |\n|---|---|---|\n" + "".join(f"| row {i} | N/A | N/A |\n" for i in range(200))
    text = GOOD + table + "=" * 80 + "\n```\n" + "nop\n" * 100 + "```\n"
    p = _P(provider, core, [text])
    assert asyncio.run(p.get_chat_response([], stream)) == text
    assert len(p.llm.calls) == 1


def test_2b_stream_hard_cap_stops_an_endless_answer(provider, core):
    endless = " ".join(f"w{i}" for i in range(20000))  # > 60000 chars, no short repeated unit
    assert len(endless) > 60000
    p = _P(provider, core, [endless, "clean"])
    assert asyncio.run(p.get_chat_response([], True)) == "clean"
    assert p.llm.stream_completed == [False]


def test_2b_degenerate_retry_trace_record_has_its_reason(core):
    h = _handler(core)
    token = core._RETRY_REASON.set("degenerate_loop")
    try:
        h.on_chat_model_start({}, _msgs("p"), invocation_params={"think": False})
    finally:
        core._RETRY_REASON.reset(token)
    h.on_llm_end(_llm_end("ok", {"eval_count": 9}))
    assert h.records[0]["retry_reason"] == "degenerate_loop" and h.records[0]["think"] is False
