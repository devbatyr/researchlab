"""B9-1 (wave 5, MP-50 review): a failed task of the core reaches the bot - the bot closes the run as failed with the reason in quality
(`core_error` or `search_cache_miss`), at once and not at the idle timeout. Offline: a local websocket server stands in for the core,
a fake client stands in for the runner's client, and the text of patch 29 is checked against the core's error path."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
import websockets

from app.config import Settings
from app.domain.models import ResearchRequest, RunStatus
from app.services.gptr_client import (
    CORE_ERROR,
    SEARCH_CACHE_MISS,
    BackendError,
    GPTRClient,
    classify_core_error,
)
from app.services.runner import ResearchRunner

ROOT = Path(__file__).resolve().parents[2]


def test_the_reason_of_a_failed_task_is_read_from_the_core_message():
    assert classify_core_error("search_cache_miss: search key bb3fba659ed86d1e (recording outputs/search_cache/evoamwqq)") == SEARCH_CACHE_MISS
    assert classify_core_error("core_error: ValueError: bad") == CORE_ERROR
    assert classify_core_error("Model context exceeded") is None  # a message the bot handles itself
    assert classify_core_error("") is None


@pytest.mark.asyncio
async def test_a_core_error_message_ends_the_run_at_once_with_the_core_text():
    """The core sends the upstream `logs` error first, then `error`; the bot must not wait for the idle timeout."""

    async def handler(websocket):
        await websocket.recv()
        await websocket.send(json.dumps({"type": "logs", "content": "error", "output": "Error: boom"}))
        await websocket.send(json.dumps({"type": "error", "output": "search_cache_miss: search key abc123 (recording x)"}))
        await websocket.wait_closed()

    server = await websockets.serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = GPTRClient(ws_url=f"ws://127.0.0.1:{port}", idle_timeout_s=60.0, total_timeout_s=60.0)
    started = time.monotonic()
    with pytest.raises(BackendError, match="search_cache_miss: search key abc123"):
        await client.run({"task": "test"})
    assert time.monotonic() - started < 10.0  # not the idle timeout (60 s here)
    server.close()
    await server.wait_closed()


def _runner_failing_with(tmp_path, message: str) -> ResearchRunner:
    class Client:
        async def run(self, payload, on_event):
            raise BackendError(message)

    settings = Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20)
    return ResearchRunner(settings=settings, gptr_client=Client())


async def _run(runner):
    async def noop(_):
        return None

    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="Test topic for the run", profile_id="systems", report_type="research_report")
    return await runner.run_task(req=req, on_progress=noop)


@pytest.mark.asyncio
async def test_a_cache_miss_closes_the_run_as_failed_with_its_reason(tmp_path):
    res = await _run(_runner_failing_with(tmp_path, "search_cache_miss: search key abc123 (recording outputs/search_cache/x)"))
    assert res.success is False and res.status == RunStatus.FAILED
    assert res.quality["core_error"] == "search_cache_miss"
    assert res.quality["core_error_detail"].startswith("search_cache_miss: search key abc123")
    assert len(res.error_message) <= 300


@pytest.mark.asyncio
async def test_another_core_error_closes_the_run_as_failed_with_core_error(tmp_path):
    res = await _run(_runner_failing_with(tmp_path, "core_error: ValueError: something broke"))
    assert res.success is False and res.status == RunStatus.FAILED
    assert res.quality == {"core_error": "core_error", "core_error_detail": "core_error: ValueError: something broke"}


@pytest.mark.asyncio
async def test_a_bot_known_backend_error_keeps_its_own_path(tmp_path):
    res = await _run(_runner_failing_with(tmp_path, "Model context exceeded"))
    assert res.success is False and not res.quality  # no core reason for an error the bot handles itself


def test_patch_29_sends_the_error_type_to_the_bot_with_a_short_text():
    src = (ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8")
    start = src.index('apply(su_path, "patch_29_core_error_to_bot"')
    block = src[start:src.index("add_marker=False)", start)]
    assert '{"type": "error", "output": _text[:200]}' in block
    assert '"search_cache_miss" if type(e).__name__ == "CacheMiss" else "core_error"' in block
