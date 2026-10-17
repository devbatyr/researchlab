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
    ns = {"os": _os, "_RETRY_REASON": core._RETRY_REASON, "_LLM_KIND": core._LLM_KIND, "call_kind": core.call_kind, "think_for": core.think_for,
          "num_predict_for": core.num_predict_for, "ollama_options": core.ollama_options}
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


@pytest.mark.parametrize("kind,calls,expected", [
    ("subqueries", None, True), ("subtopics", None, True), ("fact_sheet", None, False), ("fact_sheet", "facts", True), ("fact_sheet", "subqueries,subtopics,facts", True),
    ("report", "writer,subqueries", False), ("subtopic_report", "writer", False), ("introduction", "writer", False), ("conclusion", "writer", False),
    ("other", None, False), ("other", "other", True), ("subqueries", "", False), ("subqueries", " subtopics , facts", False),
])
@pytest.mark.parametrize("stream", [False, True])
def test_2b_think_follows_the_kind_of_the_call(provider, core, monkeypatch, kind, calls, expected, stream):
    if calls is None:
        monkeypatch.delenv("OLLAMA_THINK_CALLS", raising=False)
    else:
        monkeypatch.setenv("OLLAMA_THINK_CALLS", calls)
    monkeypatch.setenv("OLLAMA_THINK", "true")  # the old global flag does not decide any more
    token = core._LLM_KIND.set(kind)
    try:
        p = _P(provider, core, ["text"])
        assert asyncio.run(p.get_chat_response([], stream)) == "text"
    finally:
        core._LLM_KIND.reset(token)
    assert [c["think"] for c in p.llm.calls] == [expected]


@pytest.mark.parametrize("kind,env,expected", [("subqueries", None, 1500), ("subtopics", None, 1500), ("fact_sheet", None, 8000), ("subqueries", "900", 900), ("fact_sheet", "x", 8000)])
def test_2b_a_thinking_call_gets_the_num_predict_of_its_kind_and_a_plain_call_none(provider, core, monkeypatch, kind, env, expected):
    monkeypatch.setenv("OLLAMA_THINK_CALLS", "subqueries,subtopics,facts")
    for k in ("SUBQUERIES", "SUBTOPICS", "FACTS"):
        monkeypatch.delenv("OLLAMA_NUM_PREDICT_" + k, raising=False)
    if env:
        monkeypatch.setenv("OLLAMA_NUM_PREDICT_" + {"fact_sheet": "FACTS"}.get(kind, kind.upper()), env)
    token = core._LLM_KIND.set(kind)
    try:
        p = _P(provider, core, ["text", "text"])
        asyncio.run(p.get_chat_response([], False))
        assert p.llm.calls[0]["options"]["num_predict"] == expected and "num_predict" not in p.llm.calls[0]  # the client rejects a bare num_predict kwarg
        monkeypatch.setenv("OLLAMA_THINK_CALLS", "")
        p2 = _P(provider, core, ["text"])
        asyncio.run(p2.get_chat_response([], False))
        assert "options" not in p2.llm.calls[0] and p2.llm.calls[0]["think"] is False
    finally:
        core._LLM_KIND.reset(token)


@pytest.mark.parametrize("kind", ["subqueries", "subtopics", "fact_sheet", "other"])
@pytest.mark.parametrize("stream", [False, True])
def test_2b_empty_answer_of_every_thinking_kind_is_repeated_once_with_think_false(provider, core, monkeypatch, kind, stream):
    monkeypatch.setenv("OLLAMA_THINK_CALLS", "subqueries,subtopics,facts,other")
    token = core._LLM_KIND.set(kind)
    try:
        p = _P(provider, core, ["", "answer"])
        assert asyncio.run(p.get_chat_response([], stream, websocket=object() if stream else None)) == "answer"
    finally:
        core._LLM_KIND.reset(token)
    first, second = p.llm.calls
    assert first["think"] is True and (second["think"], second["_retry"]) == (False, "empty_content") and "options" not in second


def test_2b_the_writer_never_thinks_even_if_it_is_listed(provider, core, monkeypatch):
    monkeypatch.setenv("OLLAMA_THINK_CALLS", "writer,report,subtopic_report,subqueries")
    for kind in ("report", "subtopic_report", "introduction", "conclusion", "draft_titles"):
        token = core._LLM_KIND.set(kind)
        try:
            p = _P(provider, core, ["text"])
            asyncio.run(p.get_chat_response([], True, websocket=object()))
        finally:
            core._LLM_KIND.reset(token)
        assert p.llm.calls[0]["think"] is False and "options" not in p.llm.calls[0]


def test_every_call_kind_maps_to_one_of_five_and_the_defaults_are_those_of_the_decision(core, monkeypatch):
    for k in ("OLLAMA_THINK_CALLS", "TEMPERATURE_SUBQUERIES", "TEMPERATURE_SUBTOPICS", "TEMPERATURE_FACTS", "TEMPERATURE_WRITER"):
        monkeypatch.delenv(k, raising=False)
    mapped = {k: core.call_kind(k) for k in ("subqueries", "subtopics", "fact_sheet", "report", "subtopic_report", "introduction", "conclusion", "draft_titles", "zzz")}
    assert mapped == {"subqueries": "subqueries", "subtopics": "subtopics", "fact_sheet": "facts", "report": "writer", "subtopic_report": "writer",
                      "introduction": "writer", "conclusion": "writer", "draft_titles": "writer", "zzz": "other"}
    assert [core.temperature_for(k) for k in ("subqueries", "subtopics", "facts", "writer", "other")] == [0.3, 0.3, 0.1, 0.35, None]
    assert [core.think_for(k) for k in ("subqueries", "subtopics", "facts", "writer", "other")] == [True, True, False, False, False]
    assert [core.num_predict_for(k) for k in ("subqueries", "subtopics", "facts", "writer", "other")] == [1500, 1500, 8000, None, None]
    monkeypatch.setenv("TEMPERATURE_WRITER", "0.5")
    monkeypatch.setenv("TEMPERATURE_FACTS", "bogus")
    assert core.temperature_for("writer") == 0.5 and core.temperature_for("facts") == 0.1


def test_trace_record_has_the_call_kind_think_temperature_num_predict_and_eval_count(core):
    h = core._TraceCallback("fact_sheet", SimpleNamespace(model="gemma4:12b", temperature=0.1, num_ctx=32768, num_predict=5000))
    h.on_chat_model_start({}, _msgs("p"), invocation_params={"think": True, "options": {"num_predict": 8000}})
    h.on_llm_end(_llm_end("{}", {"eval_count": 321}))
    h.on_chat_model_start({}, _msgs("p"), invocation_params={"think": False})
    h.on_llm_end(_llm_end("{}", {"eval_count": 7}))
    first, second = h.records
    assert (first["call_kind"], first["think"], first["temperature"], first["num_predict"], first["eval_count"]) == ("facts", True, 0.1, 8000, 321)
    assert (second["think"], second["num_predict"], second["eval_count"]) == (False, 5000, 7)


def test_patch_28_takes_the_temperatures_from_the_kind_of_the_call():
    src = (ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8")
    assert src.count('temperature=_temperature_for("writer")') == 2 and 'temperature=_temperature_for("subqueries")' in src
    assert '_temperature_for(\\"subtopics\\")' in src and "patch_28a_subqueries_temperature" in src and '"            temperature=0.6,\\n"' in src
    assert 'temperature_for("facts")' in (ROOT / "scripts" / "core_ext" / "researchlab_facts.py").read_text(encoding="utf-8")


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
    monkeypatch.setenv("OLLAMA_THINK_CALLS", "other")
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
    monkeypatch.setenv("OLLAMA_THINK_CALLS", "other")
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


# ---- core: patch 16 (R-5.1, detailed subtopics) -----------------------------------------------------------------------

_ORIGINAL_SUBTOPICS = '''async def construct_subtopics(task, data, config, subtopics=[]):
    try:
        parser = PydanticOutputParser(pydantic_object=Subtopics)
        prompt = PromptTemplate(template="t", input_variables=[], partial_variables={})
        provider = get_llm()

        # researchlab-patch:patch_11k_subtopics_model
        model = _trace_model(provider.llm)

        chain = prompt | model | parser

        output = chain.invoke({
            "task": task,
            "data": data,
            "subtopics": subtopics,
            "max_subtopics": config.max_subtopics
        })

        return output

    except Exception as e:
        print("Exception in parsing subtopics : ", e)
        return subtopics
'''

_ORIGINAL_DETAILED = '''class D:
    def __init__(self, researcher, websocket):
        self.gpt_researcher = researcher
        self.websocket = websocket

    async def _get_all_subtopics(self):
        subtopics_data = await self.gpt_researcher.get_subtopics()

        all_subtopics = []
        if subtopics_data and subtopics_data.subtopics:
            for subtopic in subtopics_data.subtopics:
                all_subtopics.append({"task": subtopic.task})
        else:
            print(f"Unexpected subtopics data format: {subtopics_data}")

        return all_subtopics
'''


def _script_apply():
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "apply")
    ns: dict = {"os": __import__("os"), "sys": sys, "MARKER_PREFIX": "# researchlab-patch:"}
    exec(compile(ast.Module([fn], []), "apply", "exec"), ns)
    return ns["apply"]


def _patch_args(patch_id):
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "apply" and len(node.args) >= 4:
            if ast.literal_eval(node.args[1]) == patch_id:
                return ast.literal_eval(node.args[2]), ast.literal_eval(node.args[3])
    raise AssertionError(patch_id)


def _apply_twice(tmp_path, patch_id, original):
    f = tmp_path / "target.py"
    f.write_text(original, encoding="utf-8")
    old, new = _patch_args(patch_id)
    apply = _script_apply()
    apply(str(f), patch_id, old, new)
    once = f.read_text(encoding="utf-8")
    apply(str(f), patch_id, old, new)
    assert f.read_text(encoding="utf-8") == once  # idempotent
    assert f"# researchlab-patch:{patch_id}" in once and once != original
    return once


class _Subtopics:
    def __init__(self, items):
        self.subtopics = [SimpleNamespace(task=t) for t in items]


class _Model:
    """Fake bound ChatOllama: `outputs` are consumed one per invoke; records the bound `think` and retry reason."""

    def __init__(self, outputs, log, core, bound=None):
        self.outputs, self.log, self.core, self.bound = outputs, log, core, bound or {}

    def bind(self, **kw):
        return _Model(self.outputs, self.log, self.core, {**self.bound, **kw})

    def run(self, payload):
        self.log.append({**self.bound, "retry": self.core._RETRY_REASON.get()})
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class _Chain:
    def __init__(self, model):
        self.model = model

    def invoke(self, payload):
        return self.model.run(payload)


class _Piece:
    def __or__(self, other):
        return _Piece2(other)


class _Piece2:
    def __init__(self, model):
        self.model = model

    def __or__(self, parser):
        return _Chain(self.model)


def _subtopics_fn(tmp_path, core, outputs, ollama=True, monkeypatch=None):
    patched = _apply_twice(tmp_path, "patch_16a_subtopics_think_retry", _ORIGINAL_SUBTOPICS)
    patched = patched.replace("from ..llm_provider.generic.base import _RETRY_REASON", "from fake_base import _RETRY_REASON")
    patched = patched.replace("from ..llm_provider.generic.base import think_for as _think_for, num_predict_for as _num_predict_for, ollama_options as _ollama_options",
                              "from fake_base import think_for as _think_for, num_predict_for as _num_predict_for, ollama_options as _ollama_options")
    log: list = []
    stub_ollama = types.ModuleType("langchain_ollama")
    stub_ollama.ChatOllama = _FakeChatOllama  # type: ignore[attr-defined]
    fake_base = types.ModuleType("fake_base")
    fake_base._RETRY_REASON = core._RETRY_REASON  # type: ignore[attr-defined]
    fake_base.think_for, fake_base.num_predict_for = core.think_for, core.num_predict_for  # type: ignore[attr-defined]
    fake_base.ollama_options = core.ollama_options  # type: ignore[attr-defined]
    llm = _FakeChatOllama([], core) if ollama else object()
    model = _Model(outputs, log, core)
    ns = {
        "PydanticOutputParser": lambda **kw: object(),
        "Subtopics": object,
        "PromptTemplate": lambda **kw: _Piece(),
        "get_llm": lambda: SimpleNamespace(llm=llm),
        "_trace_model": lambda _l: model,
    }
    monkeypatch.setitem(sys.modules, "langchain_ollama", stub_ollama)
    monkeypatch.setitem(sys.modules, "fake_base", fake_base)
    exec(compile(patched, "patch_16a", "exec"), ns)
    return ns["construct_subtopics"], log


def _cfg():
    return SimpleNamespace(max_subtopics=3)


def test_16a_passes_think_from_env_and_does_not_repeat_a_good_answer(tmp_path, core, monkeypatch):
    import asyncio

    monkeypatch.setenv("OLLAMA_THINK_CALLS", "subqueries")  # subtopics are not listed
    fn, log = _subtopics_fn(tmp_path, core, [_Subtopics(["a", "b"])], monkeypatch=monkeypatch)
    out = asyncio.run(fn("t", "d", _cfg()))
    assert [s.task for s in out.subtopics] == ["a", "b"]
    assert log == [{"think": False, "retry": None}]

    monkeypatch.delenv("OLLAMA_THINK_CALLS", raising=False)  # the default list has subtopics: think with the limit of the kind
    monkeypatch.delenv("OLLAMA_NUM_PREDICT_SUBTOPICS", raising=False)
    fn, log = _subtopics_fn(tmp_path, core, [_Subtopics(["a"])], monkeypatch=monkeypatch)
    asyncio.run(fn("t", "d", _cfg()))
    assert log[0]["think"] is True and log[0]["options"]["num_predict"] == 1500 and log[0]["retry"] is None and "num_predict" not in log[0]
    monkeypatch.setenv("OLLAMA_NUM_PREDICT_SUBTOPICS", "700")
    fn, log = _subtopics_fn(tmp_path, core, [_Subtopics(["a"])], monkeypatch=monkeypatch)
    asyncio.run(fn("t", "d", _cfg()))
    assert log[0]["think"] is True and log[0]["options"]["num_predict"] == 700


@pytest.mark.parametrize("first", [Exception("Invalid json output: "), _Subtopics([])])
def test_16a_repeats_once_with_think_false_when_empty_or_unparseable(tmp_path, core, monkeypatch, first):
    import asyncio

    monkeypatch.delenv("OLLAMA_THINK_CALLS", raising=False)
    monkeypatch.delenv("OLLAMA_NUM_PREDICT_SUBTOPICS", raising=False)
    fn, log = _subtopics_fn(tmp_path, core, [first, _Subtopics(["x"])], monkeypatch=monkeypatch)
    out = asyncio.run(fn("t", "d", _cfg()))
    assert [s.task for s in out.subtopics] == ["x"]
    assert log[0]["think"] is True and log[0]["options"]["num_predict"] == 1500 and log[1]["think"] is False and log[1]["retry"] == "empty_subtopics" and len(log) == 2
    assert core._RETRY_REASON.get() is None  # reset after the repeat


def test_16a_repeats_only_once_and_falls_back_to_the_old_return(tmp_path, core, monkeypatch):
    import asyncio

    fn, log = _subtopics_fn(tmp_path, core, [Exception("bad"), Exception("worse")], monkeypatch=monkeypatch)
    out = asyncio.run(fn("t", "d", _cfg(), subtopics=[]))
    assert out == []  # the caller's `subtopics` argument, as before the patch
    assert len(log) == 2

    fn, log = _subtopics_fn(tmp_path, core, [_Subtopics([]), Exception("bad")], monkeypatch=monkeypatch)
    assert asyncio.run(fn("t", "d", _cfg())).subtopics == [] and len(log) == 2

    fn, log = _subtopics_fn(tmp_path, core, [_Subtopics([]), _Subtopics([])], monkeypatch=monkeypatch)
    out = asyncio.run(fn("t", "d", _cfg()))
    assert out.subtopics == [] and len(log) == 2


def test_16a_other_providers_are_untouched(tmp_path, core, monkeypatch):
    import asyncio

    fn, log = _subtopics_fn(tmp_path, core, [_Subtopics([])], ollama=False, monkeypatch=monkeypatch)
    out = asyncio.run(fn("t", "d", _cfg()))
    assert out.subtopics == [] and log == [{"retry": None}]  # no think binding, no repeat


class _WS:
    def __init__(self):
        self.sent = []

    async def send_json(self, data):
        self.sent.append(data)


def _detailed(tmp_path, subtopics_data, websocket):
    import asyncio

    patched = _apply_twice(tmp_path, "patch_16b_no_subtopics_error", _ORIGINAL_DETAILED)
    ns: dict = {}
    exec(compile(patched, "patch_16b", "exec"), ns)

    async def get_subtopics():
        return subtopics_data

    d = ns["D"](SimpleNamespace(get_subtopics=get_subtopics), websocket)
    return asyncio.run(d._get_all_subtopics())


def test_16b_returns_the_subtopics_when_there_are_some(tmp_path):
    ws = _WS()
    assert _detailed(tmp_path, _Subtopics(["a", "b"]), ws) == [{"task": "a"}, {"task": "b"}]
    assert ws.sent == []


@pytest.mark.parametrize("data", [_Subtopics([]), None, []])
def test_16b_no_subtopics_sends_an_error_and_raises_instead_of_a_degraded_report(tmp_path, data):
    ws = _WS()
    with pytest.raises(RuntimeError, match="^no_subtopics"):
        _detailed(tmp_path, data, ws)
    assert len(ws.sent) == 1 and ws.sent[0]["type"] == "error" and ws.sent[0]["output"].startswith("no_subtopics")


def test_16b_works_without_a_websocket(tmp_path):
    with pytest.raises(RuntimeError, match="^no_subtopics"):
        _detailed(tmp_path, _Subtopics([]), None)


def test_options_keep_the_model_fields_and_only_the_limit_changes(core):
    llm = SimpleNamespace(num_ctx=32768, temperature=0.3, num_predict=None, top_p=0.9, stop=None)
    opts = core.ollama_options(llm, 1500)
    assert opts["num_ctx"] == 32768 and opts["temperature"] == 0.3 and opts["top_p"] == 0.9 and opts["num_predict"] == 1500 and opts["seed"] is None
    bound = SimpleNamespace(bound=llm, kwargs={})  # a RunnableBinding from with_config(callbacks=...)
    assert core.ollama_options(bound, 7)["temperature"] == 0.3 and core.ollama_options(bound, 7)["num_predict"] == 7
    assert set(opts) == set(core._OLLAMA_OPTIONS)


def test_a_bare_num_predict_call_kwarg_is_never_used_the_client_rejects_it():
    src = (ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8")
    assert 'call_kwargs["num_predict"]' not in src and 'call_kwargs["options"] = ollama_options(' in src
    assert 'bind(think=_think, **({"num_predict"' not in src
