from app.domain.models import ProgressSnapshot, Stage
from app.services.progress import apply_event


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
