import base64
import os
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, IntEnum
from typing import Any, Dict, List, Optional, Tuple

from .coverage import parse_topic_aspects
from .library import LibraryPlan
from .topic_aspects import hardware_pinned, parse_aspects


def generate_run_id() -> str:
    """Generate 8-character base32 run ID from 5 random bytes."""
    return base64.b32encode(os.urandom(5)).decode("ascii").lower()


class Stage(IntEnum):
    IDLE = 0
    QUEUED = 1
    PLANNING = 2
    COLLECTING = 3
    SYNTHESIS = 4
    COMPLETED = 5
    FAILED = 6
    CANCELLED = 7


class RunStatus(str, Enum):
    DRAFT = "draft"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    OK = "ok"
    DEGRADED = "degraded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


@dataclass
class UserPrefs:
    user_id: int
    profile: str
    tone: str
    report_type: str
    source: str
    updated_at: Optional[datetime] = None


@dataclass
class RunRecord:
    run_id: str
    user_id: int
    chat_id: int
    status_msg_id: Optional[int]
    request: Dict[str, Any]
    status: str
    stage: Optional[int] = None
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    sources: Optional[List[str]] = None
    report_chars: Optional[int] = None
    artifacts: Optional[Dict[str, Any]] = None
    quality: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@dataclass
class ResearchRequest:
    user_id: int
    chat_id: int
    status_msg_id: int
    query: str
    profile_id: str = "systems"
    report_type: str = "detailed_report"
    tone: str = "Analytical"
    report_source: str = "web"
    run_id: Optional[str] = None
    search_replay: Optional[str] = None  # SEARCH_CACHE=replay: the run id of the recording to replay (development tool)
    aspects: List[str] = field(default_factory=list)  # MP-31: aspects of the topic (the runner fills them; empty = parsed from the query)
    repeat_of: Optional[str] = None  # MP-43: run_id of the first run of the same topic and settings: the facts of both runs are compared
    parent_run_id: Optional[str] = None  # MP-50: the run this one deepens (the snapshot of the parent is its document)
    extra_document: Optional[str] = None  # MP-52: a file the user sent for the repeat (relative to my-docs, e.g. ../outputs/uploads/…)

    def to_gptr_payload(self, profile: Dict[str, Any], language: str, plan: Optional[LibraryPlan] = None) -> Dict[str, Any]:
        headers: Dict[str, Any] = {
            "profile_id": profile.get("id", self.profile_id),
            "language": language,
            "agent_name": profile.get("agent_name", ""),
            "agent_role_prompt": profile.get("role_prompt", ""),
            "subquery_guidance": profile.get("subquery_guidance", ""),
            "report_instructions": profile.get("report_instructions", ""),
            "run_id": self.run_id,  # SEARCH_CACHE=record names the recording after the run
            # MP-11 / MP-21: the core decides tier / type / version of every source by these domain lists
            "source_tiers": {
                "primary_domains": list(profile.get("primary_domains") or []),
                "secondary_domains": list(profile.get("secondary_domains") or []),
                "deny_domains": list(profile.get("deny_domains") or []),
            },
        }
        if self.search_replay:
            headers["search_replay"] = self.search_replay
        if plan is not None:
            if plan.document_files is not None:
                headers["document_files"] = list(plan.document_files)  # relative to my-docs: the core reads exactly these files
            if plan.library is not None:
                headers["library"] = dict(plan.library)
        topic_aspects = self.aspects or parse_topic_aspects(self.query)
        if len(topic_aspects) >= 2:
            headers["aspects"] = list(topic_aspects)  # MP-31: the writer gets the list and the `## Coverage` rule
        # MP-13: aspects of a `<component>: a, b and c` topic go first as queries of their own (all profiles);
        # Rule C6: the hardware profile adds one short pinned query: the component tokens and `reference manual`
        aspects = parse_aspects(self.query)
        if aspects:
            headers["aspect_subqueries"] = aspects
        if profile.get("id", self.profile_id) == "hardware":
            pinned = hardware_pinned(self.query)
            if pinned:
                headers["pinned_subqueries"] = pinned

        gptr_source = "local" if self.report_source == "my_docs" else self.report_source  # "hybrid" goes to the core as it is (MP-61)
        if plan is not None:  # MP-62: the library may switch web -> hybrid and adds its files to the documents
            gptr_source = plan.report_source
        return {
            "task": self.query,
            "report_type": self.report_type,
            "report_source": gptr_source,
            "source_urls": [],
            "document_urls": [],
            "tone": self.tone,
            "query_domains": [],
            "headers": headers,
        }


@dataclass(frozen=True)
class ProgressSnapshot:
    stage: Stage = Stage.IDLE
    last_log: str = ""
    subqueries_total: int = 0
    subqueries_done: int = 0
    sources: Tuple[str, ...] = ()
    subtopics_total: int = 0
    subtopics_done: int = 0

    def with_stage(self, stage: Stage) -> "ProgressSnapshot":
        return ProgressSnapshot(
            stage=stage,
            last_log=self.last_log,
            subqueries_total=self.subqueries_total,
            subqueries_done=self.subqueries_done,
            sources=self.sources,
            subtopics_total=self.subtopics_total,
            subtopics_done=self.subtopics_done,
        )

    def with_subqueries(self, total: int) -> "ProgressSnapshot":
        return ProgressSnapshot(
            stage=self.stage,
            last_log=self.last_log,
            subqueries_total=total,
            subqueries_done=0,
            sources=self.sources,
            subtopics_total=self.subtopics_total,
            subtopics_done=self.subtopics_done,
        )

    def next_subquery(self) -> "ProgressSnapshot":
        return ProgressSnapshot(
            stage=self.stage,
            last_log=self.last_log,
            subqueries_total=self.subqueries_total,
            subqueries_done=self.subqueries_done + 1,
            sources=self.sources,
            subtopics_total=self.subtopics_total,
            subtopics_done=self.subtopics_done,
        )

    def add_source(self, url: Optional[str]) -> "ProgressSnapshot":
        if not url or url in self.sources:
            return self
        return ProgressSnapshot(
            stage=self.stage,
            last_log=self.last_log,
            subqueries_total=self.subqueries_total,
            subqueries_done=self.subqueries_done,
            sources=(*self.sources, url),
            subtopics_total=self.subtopics_total,
            subtopics_done=self.subtopics_done,
        )

    def with_subtopics(self, count_or_list: Any) -> "ProgressSnapshot":
        total = len(count_or_list) if isinstance(count_or_list, (list, tuple)) else int(count_or_list or 0)
        return ProgressSnapshot(
            stage=self.stage,
            last_log=self.last_log,
            subqueries_total=self.subqueries_total,
            subqueries_done=self.subqueries_done,
            sources=self.sources,
            subtopics_total=total,
            subtopics_done=0,
        )

    def next_section(self, section_name: str = "") -> "ProgressSnapshot":
        return ProgressSnapshot(
            stage=self.stage,
            last_log=section_name or self.last_log,
            subqueries_total=self.subqueries_total,
            subqueries_done=self.subqueries_done,
            sources=self.sources,
            subtopics_total=self.subtopics_total,
            subtopics_done=self.subtopics_done + 1,
        )

    def with_last_log(self, text: str) -> "ProgressSnapshot":
        return ProgressSnapshot(
            stage=self.stage,
            last_log=text,
            subqueries_total=self.subqueries_total,
            subqueries_done=self.subqueries_done,
            sources=self.sources,
            subtopics_total=self.subtopics_total,
            subtopics_done=self.subtopics_done,
        )


@dataclass(frozen=True)
class RunResult:
    success: bool
    status: RunStatus
    error_message: Optional[str] = None
    error_type: Optional[str] = None
    report_content: str = ""
    organized_files: Dict[str, str] = field(default_factory=dict)
    raw_paths: Dict[str, str] = field(default_factory=dict)
    duration_s: float = 0.0
    report_chars: int = 0
    grounding: Dict[str, Any] = field(default_factory=dict)
    quality: Dict[str, Any] = field(default_factory=dict)
