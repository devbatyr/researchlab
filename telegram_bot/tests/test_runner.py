import asyncio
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
