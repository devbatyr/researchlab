import asyncio
from pathlib import Path
import pytest

from app.config import Settings
from app.services.gptr_client import GPTRClient
from app.services.runner import ResearchRunner


@pytest.fixture
def runner():
    settings = Settings(telegram_bot_token="test")
    gptr_client = GPTRClient(ws_url="ws://dummy:8000")
    return ResearchRunner(settings=settings, gptr_client=gptr_client)


def test_runner_try_reserve_atomic(runner):
    user_id = 12345
    # First reservation succeeds
    assert runner.try_reserve(user_id) is True
    assert runner.is_running(user_id) is True

    # Immediate second reservation fails (race condition S1 blocked)
    assert runner.try_reserve(user_id) is False

    # After removal, reservation succeeds again
    runner.remove_task(user_id)
    assert runner.is_running(user_id) is False
    assert runner.try_reserve(user_id) is True


@pytest.mark.asyncio
async def test_runner_cancel(runner):
    user_id = 99999
    assert runner.try_reserve(user_id) is True

    # Simulate running task
    async def dummy_work():
        await asyncio.sleep(10.0)

    task = asyncio.create_task(dummy_work())
    runner.set_task(user_id, task)

    assert runner.is_running(user_id) is True
    cancelled = await runner.cancel(user_id)
    assert cancelled is True
    assert task.cancelled()
    assert runner.is_running(user_id) is False


@pytest.mark.asyncio
async def test_runner_shutdown(runner):
    runner.try_reserve(1)
    runner.try_reserve(2)

    async def sleep_task():
        await asyncio.sleep(5.0)

    t1 = asyncio.create_task(sleep_task())
    t2 = asyncio.create_task(sleep_task())
    runner.set_task(1, t1)
    runner.set_task(2, t2)

    await runner.shutdown()
    assert runner.is_shutting_down is True
    assert t1.cancelled()
    assert t2.cancelled()


@pytest.mark.asyncio
async def test_runner_quality_validation_before_frontmatter(tmp_path, monkeypatch):
    """P22: Quality check must validate the raw report body before prepending frontmatter."""
    from app.domain.models import ResearchRequest, RunStatus

    settings = Settings(
        telegram_bot_token="test",
        outputs_dir=str(tmp_path),
        min_report_chars=500
    )

    # Mock GPTR client that returns short report (~200 chars, less than 500)
    short_content = "Короткий отчет. " * 10  # ~160 chars
    report_file = tmp_path / "task_123.md"
    report_file.write_text(short_content, encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            await on_event({"type": "path", "output": {"md": str(report_file)}})
            return {"md": str(report_file)}

    runner = ResearchRunner(settings=settings, gptr_client=MockGPTRClient())
    req = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query="Тест",
        run_id="testrun1",
        profile_id="systems",
    )

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)

    # Must fail quality validation
    assert res.success is False
    assert res.status == RunStatus.FAILED
    assert res.error_type == "QualityValidationError"
    assert res.report_chars == len(short_content.strip())

    # Frontmatter must NOT have been written to the file
    content_on_disk = Path(res.organized_files["md"]).read_text(encoding="utf-8")
    assert not content_on_disk.startswith("---")


@pytest.mark.asyncio
async def test_runner_report_chars_without_frontmatter(tmp_path):
    """P22: For successful report, report_chars must equal raw body length."""
    from app.domain.models import ResearchRequest, RunStatus

    settings = Settings(
        telegram_bot_token="test",
        outputs_dir=str(tmp_path),
        min_report_chars=500
    )

    # Mock GPTR client that returns valid report (> 500 chars)
    body_content = "Подробный инженерный отчет с фактами и метриками. " * 20  # ~1000 chars
    report_file = tmp_path / "task_456.md"
    report_file.write_text(body_content, encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            await on_event({"type": "path", "output": {"md": str(report_file)}})
            return {"md": str(report_file)}

    runner = ResearchRunner(settings=settings, gptr_client=MockGPTRClient())
    req = ResearchRequest(
        user_id=2,
        chat_id=2,
        status_msg_id=2,
        query="Тест длинного отчета",
        run_id="testrun2",
        profile_id="hardware",
    )

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)

    assert res.success is True
    assert res.status == RunStatus.COMPLETED
    # report_chars must equal the raw body length, not body + frontmatter
    assert res.report_chars == len(body_content.strip())
    # The final report on disk and in res.report_content does have frontmatter
    assert res.report_content.startswith("---")
    assert len(res.report_content) > res.report_chars
