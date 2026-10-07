from typing import Any, Dict

from ..domain.models import ProgressSnapshot, Stage

STAGE_BY_CONTENT: Dict[str, Stage] = {
    **dict.fromkeys(["starting_research", "agent_generated", "planning_research", "subqueries"], Stage.PLANNING),
    **dict.fromkeys([
        "running_subquery_research", "researching", "scraping_urls", "scraping_content",
        "scraping_images", "scraping_complete", "fetching_query_content", "added_source_url"
    ], Stage.COLLECTING),
    **dict.fromkeys([
        "research_step_finalized", "generating_subtopics", "subtopics_generated", "writing_report",
        "generating_draft_sections", "draft_sections_generated", "fetching_relevant_written_content",
        "writing_introduction", "introduction_written", "writing_conclusion", "conclusion_written",
        "report_written"
    ], Stage.SYNTHESIS),
}


def apply_event(snap: ProgressSnapshot, ev: Dict[str, Any]) -> ProgressSnapshot:
    """Pure transformation: (snapshot, GPTR event) -> new snapshot. Unknown keys keep the current stage."""
    content = str(ev.get("content", ""))
    output = str(ev.get("output", ""))

    # Update stage if recognized
    stage = STAGE_BY_CONTENT.get(content)
    if stage and stage > snap.stage:
        snap = snap.with_stage(stage)

    if content == "subqueries":
        meta = ev.get("metadata") or []
        snap = snap.with_subqueries(len(meta) if isinstance(meta, (list, tuple)) else int(meta or 0))
    elif content == "running_subquery_research":
        snap = snap.next_subquery()
    elif content == "added_source_url":
        url = ev.get("metadata") or output.replace("✅ Added source url to research:", "").strip()
        snap = snap.add_source(str(url))
    elif content == "subtopics_generated":
        snap = snap.with_subtopics(ev.get("metadata"))
    elif content == "writing_report":
        snap = snap.next_section(output[:200])

    if output:
        snap = snap.with_last_log(output[:3500])

    return snap
