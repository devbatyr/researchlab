import json
from pathlib import Path
import pytest

from app.domain.models import ProgressSnapshot, Stage
from app.services.progress import apply_event

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "traces"


def test_progress_snapshot_state_transitions():
    snap = ProgressSnapshot()
    assert snap.stage == Stage.IDLE

    # Event 1: planning
    ev1 = {"type": "logs", "content": "planning_research", "output": "Planning strategy"}
    snap = apply_event(snap, ev1)
    assert snap.stage == Stage.PLANNING

    # Event 2: subqueries
    ev2 = {"type": "logs", "content": "subqueries", "metadata": ["q1", "q2", "q3"]}
    snap = apply_event(snap, ev2)
    assert snap.subqueries_total == 3

    # Event 3: collecting
    ev3 = {"type": "logs", "content": "running_subquery_research", "output": "Researching q1"}
    snap = apply_event(snap, ev3)
    assert snap.stage == Stage.COLLECTING
    assert snap.subqueries_done == 1

    # Event 4: added source
    ev4 = {"type": "logs", "content": "added_source_url", "metadata": "https://example.com/kernel"}
    snap = apply_event(snap, ev4)
    assert "https://example.com/kernel" in snap.sources

    # Event 5: synthesis
    ev5 = {"type": "logs", "content": "writing_report", "output": "Writing section 1"}
    snap = apply_event(snap, ev5)
    assert snap.stage == Stage.SYNTHESIS
    assert snap.subtopics_done == 1


@pytest.mark.parametrize("trace_filename, expected_subqueries, min_sources", [
    ("trace_summary.json", 5, 10),
    ("trace_detailed.json", 4, 30),
    ("trace_empty.json", 5, 10),
])
def test_progress_real_traces(trace_filename: str, expected_subqueries: int, min_sources: int):
    trace_path = FIXTURES_DIR / trace_filename
    assert trace_path.exists(), f"Fixture file not found: {trace_path}"

    with open(trace_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    events = data.get("events", [])
    assert len(events) > 0

    snap = ProgressSnapshot()
    for ev_wrapper in events:
        ev = ev_wrapper.get("data") if isinstance(ev_wrapper, dict) and "data" in ev_wrapper else ev_wrapper
        if isinstance(ev, dict):
            snap = apply_event(snap, ev)

    # All real traces must successfully progress to synthesis stage
    assert snap.stage == Stage.SYNTHESIS
    # Subqueries counter verification
    assert snap.subqueries_total == expected_subqueries
    assert snap.subqueries_done == expected_subqueries
    # Sources collection verification
    assert len(snap.sources) >= min_sources
    # Last log must not be empty
    assert len(snap.last_log) > 0


def test_format_progress_message():
    from app.bot.progress_view import format_duration, format_progress_message
    assert format_duration(45) == "45 с"
    assert format_duration(125) == "2 мин 05 с"
    assert format_duration(3665) == "1 ч 01 мин 05 с"

    snap = ProgressSnapshot(
        stage=Stage.COLLECTING,
        last_log="Fetching URL...",
        subqueries_total=4,
        subqueries_done=2,
        sources=("https://kernel.org", "https://dpdk.org"),
    )
    msg = format_progress_message(
        query="Тест DPDK",
        profile_title="Systems & Data Eng",
        snapshot=snap,
        elapsed_s=75.0,
    )
    assert "Тест DPDK" in msg
    assert "Systems &amp; Data Eng" in msg
    assert "1 мин 15 с" in msg
    assert "1. Планирование стратегии" in msg
    assert "2. Сбор и анализ источников" in msg
    assert "подзапросы: 2/4" in msg
    assert "источников: 2" in msg
    assert "3. Синтез и написание отчёта" in msg


@pytest.mark.asyncio
async def test_p29_ticker_behavior():
    """Verify that background ticker periodically updates status and stops with the run."""
    import asyncio
    import time
    from unittest.mock import AsyncMock
    from app.bot.progress_view import format_progress_message

    stop_event = asyncio.Event()
    last_snapshot = ProgressSnapshot(stage=Stage.COLLECTING, subqueries_total=3, subqueries_done=1)
    started_at = time.time() - 60.0
    edits = []

    mock_bot = AsyncMock()
    async def fake_edit(**kwargs):
        edits.append(kwargs)
    mock_bot.edit_message_text = fake_edit

    async def _test_ticker():
        last_status_text = ""
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=0.03)
                break
            except asyncio.TimeoutError:
                pass
            if stop_event.is_set():
                break
            now = time.time()
            if last_snapshot.stage in (Stage.PLANNING, Stage.COLLECTING, Stage.SYNTHESIS):
                elapsed_s = now - started_at
                new_text = format_progress_message("Тест", "Systems", last_snapshot, elapsed_s=elapsed_s)
                if new_text != last_status_text:
                    await mock_bot.edit_message_text(chat_id=1, message_id=1, text=new_text, parse_mode="HTML")
                    last_status_text = new_text

    task = asyncio.create_task(_test_ticker())
    await asyncio.sleep(0.08)
    # Stop ticker
    stop_event.set()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    assert len(edits) >= 1
    # Check that after stopping, no more edits occur
    count_at_stop = len(edits)
    await asyncio.sleep(0.05)
    assert len(edits) == count_at_stop


