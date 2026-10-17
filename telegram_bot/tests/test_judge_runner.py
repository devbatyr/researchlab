"""MP-41 step 2: the judge wired into the runner behind JUDGE_ENABLED (off by default); Ollama is mocked."""

import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.config import Settings
from app.domain.models import ResearchRequest, RunStatus
from app.services import runner as runner_module
from app.services.judge import judge_banner_line, judge_report
from app.services.runner import ResearchRunner

BODY = "x" * 200
LWN = "https://lwn.net/Articles/879724"
MAN = "https://man7.org/linux/man-pages/man2/io_uring_setup.2.html"
CONTEXT = (
    f"[1] Source: {MAN} | Tier: primary | Type: docs\nTitle: io_uring_setup(2)\nContent: By default io_uring interrupts a task. {BODY}\n\n"
    f"[2] Source: {LWN} | Tier: secondary | Type: article (may describe unmerged proposals)\nTitle: LWN\nContent: IORING_REGISTER_TX_CTX registers a context. {BODY}\n"
)
SMAP = {1: MAN, 2: LWN}
REPORT = ("# Ring\n\nThe ring interrupts a task by default [1]. The application registers a context with `IORING_REGISTER_TX_CTX` [2].\n"
          "| Offset | Not stated in the collected sources | [1] |\n\n## Conclusion\n\nDone [1].\n")
FLAGGED = {"model": "gemma4:12b", "think": False, "claims": 3, "judged": 3, "verdicts": {"supported": 2, "proposal_or_outdated": 1},
           "flagged": [{"id": 2, "verdict": "proposal_or_outdated", "reason": "RFC", "quote": "q", "cited": [2], "claim": "The application registers a context [2]."}],
           "unsupported": 1, "seconds": 4.2, "timeout": False, "failed_calls": 0, "skipped_gap": 1}


async def _run(tmp_path, settings_kw, run_id="run_judge"):
    report = tmp_path / "r.md"
    report.write_text(REPORT, encoding="utf-8")
    trace = tmp_path / "t.json"
    trace.write_text(json.dumps({"events": [], "content": {"context": [CONTEXT], "source_map": {str(k): v for k, v in SMAP.items()}}}), encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            return {"md": str(report), "json": str(trace)}

    runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20, **settings_kw),
                            gptr_client=MockGPTRClient())
    req = ResearchRequest(user_id=45, chat_id=45, status_msg_id=45, query="io_uring", run_id=run_id, profile_id="systems", report_type="research_report")

    async def _noop(x):
        pass

    return await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)


def test_settings_defaults_are_off_gemma_no_think_180_s(monkeypatch):
    for k in ("JUDGE_ENABLED", "JUDGE_MODEL", "JUDGE_THINK", "JUDGE_TIMEOUT_S"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(telegram_bot_token="t", _env_file=None)
    assert (s.judge_enabled, s.judge_model, s.judge_think, s.judge_timeout_s) == (False, "gemma4:12b", False, 180.0)
    monkeypatch.setenv("JUDGE_ENABLED", "true")
    monkeypatch.setenv("JUDGE_TIMEOUT_S", "90")
    s2 = Settings(telegram_bot_token="t", _env_file=None)
    assert s2.judge_enabled is True and s2.judge_timeout_s == 90.0


async def test_disabled_judge_is_not_called_and_the_report_is_unchanged(tmp_path, monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("the judge must not be called")

    monkeypatch.setattr(runner_module, "judge_report", boom)
    res = await _run(tmp_path, {})
    assert res.success and res.quality["judge_unsupported"] is None and "judge" not in res.quality
    assert "⚖️" not in res.report_content and "Warning: judge" not in res.report_content


async def test_enabled_judge_writes_the_block_the_count_and_a_banner_line_without_touching_the_text(tmp_path, monkeypatch):
    seen = {}

    async def fake(report_md, chunks, smap, **kw):
        seen.update(kw, smap=smap)
        return FLAGGED

    monkeypatch.setattr(runner_module, "judge_report", fake)
    on = await _run(tmp_path, {"judge_enabled": True}, "run_on")
    assert on.quality["judge"] == FLAGGED and on.quality["judge_unsupported"] == 1
    assert seen["model"] == "gemma4:12b" and seen["think"] is False and seen["timeout_s"] == 180.0 and seen["smap"] == SMAP
    line = [ln for ln in on.report_content.splitlines() if "⚖️ судья: 1 пометок" in ln]
    assert line and "proposal_or_outdated [2]" in line[0]
    monkeypatch.setattr(runner_module, "judge_report", None)
    off = await _run(tmp_path, {}, "run_off")
    body = lambda t: [ln for ln in t.splitlines() if "⚖️" not in ln and not ln.startswith(("date:", "duration_seconds:", "  judge"))]  # noqa: E731
    assert [ln for ln in body(on.report_content) if "judge" not in ln.lower()] == [ln for ln in body(off.report_content) if "judge" not in ln.lower()]
    assert '  judge_unsupported: 1' in on.report_content


async def test_judge_error_and_timeout_do_not_fail_the_run(tmp_path, monkeypatch):
    async def broken(*a, **k):
        raise ConnectionError("ollama down")

    monkeypatch.setattr(runner_module, "judge_report", broken)
    res = await _run(tmp_path, {"judge_enabled": True}, "run_err")
    assert res.success and res.status == RunStatus.COMPLETED
    assert res.quality["judge"]["error"].startswith("ConnectionError") and res.quality["judge_unsupported"] is None
    assert "⚖️" not in res.report_content

    async def timed_out(*a, **k):
        return {**FLAGGED, "timeout": True, "judged": 1, "flagged": [], "unsupported": 0}

    monkeypatch.setattr(runner_module, "judge_report", timed_out)
    res2 = await _run(tmp_path, {"judge_enabled": True}, "run_to")
    assert res2.success and res2.quality["judge"]["timeout"] is True and res2.quality["judge_unsupported"] == 0 and "⚖️" not in res2.report_content


def test_banner_line_is_short_and_empty_without_flags():
    assert judge_banner_line({"flagged": []}) == ""
    many = {"flagged": [{"id": i, "verdict": "not_supported", "cited": [1], "claim": "claim number %d" % i} for i in range(1, 8)]}
    line = judge_banner_line(many)
    assert "⚖️ судья: 7 пометок" in line and line.endswith("(+2)") and line.count("#") == 5


async def test_judge_report_filters_claims_and_counts_against_a_fake_ollama():
    calls = []

    async def handler(request):
        body = await request.json()
        calls.append(body)
        text = body["messages"][1]["content"]
        out = [{"id": i, "verdict": "proposal_or_outdated" if "TX_CTX" in text and i == 1 else "supported", "reason": "r", "quote": ""} for i in (1, 2, 3) if f"\n{i}. " in text]
        return web.json_response({"message": {"content": json.dumps({"verdicts": out})}, "prompt_eval_count": 50, "eval_count": 5})

    app = web.Application()
    app.router.add_post("/api/chat", handler)
    server = TestServer(app)
    await server.start_server()
    try:
        j = await judge_report(REPORT, [CONTEXT], SMAP, base_url=f"http://{server.host}:{server.port}", model="m", timeout_s=30)
    finally:
        await server.close()
    assert j["skipped_gap"] == 1 and j["claims"] == 4 and j["timeout"] is False
    assert j["unsupported"] == 1 and j["flagged"][0]["verdict"] == "proposal_or_outdated" and j["flagged"][0]["cited"] == [2]
    prompts = " ".join(c["messages"][1]["content"] for c in calls)
    assert "Not stated" not in prompts and "Type: article" in prompts and "[2] Source: https://lwn.net/Articles/879724" in prompts
