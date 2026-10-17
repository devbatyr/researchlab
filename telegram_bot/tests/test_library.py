"""MP-62 (wave 5): the library of primary sources - library.yaml, the matching of the topic, the plan of a run, the payload, the card line."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.domain.library import (
    LIBRARY_DIR,
    load_library,
    matched_entries,
    resolve,
    topic_matches,
    user_documents,
)
from app.domain.models import ResearchRequest
from app.services.runner import format_yaml_metadata

E1 = "DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers"
E2 = "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms"
E3 = "Raft consensus protocol: log replication, leader election and split-brain safety guarantees"
E4 = "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams"
E5 = E2  # the detailed report of the E2 topic
E6 = "PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees"

YAML = """
entries:
  - match: [STM32F4]
    files: [st/RM0090.pdf]
    version: RM0090
  - match: [DPDK, rte_ring]
    files: [dpdk/prog_guide_ring_lib.md]
    version: prog_guide_ring_lib
  - match: [TOO, SHORT]
    files: []
  - "not a mapping"
"""


def _library(root: Path, present: tuple[str, ...] = ("st/RM0090.pdf",)) -> Path:
    (root / LIBRARY_DIR).mkdir(parents=True, exist_ok=True)
    for rel in present:
        p = root / LIBRARY_DIR / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"%PDF-1.4 synthetic")
    (root / "library.yaml").write_text(YAML, encoding="utf-8")
    return root


# ---- the file ---------------------------------------------------------------------------------------------------------------------------------------------


def test_the_yaml_gives_the_valid_entries_and_skips_the_broken_ones(tmp_path):
    _library(tmp_path)
    entries = load_library(str(tmp_path / "library.yaml"))
    assert [(e.match, e.files, e.version) for e in entries] == [
        (["STM32F4"], ["st/RM0090.pdf"], "RM0090"),
        (["DPDK", "rte_ring"], ["dpdk/prog_guide_ring_lib.md"], "prog_guide_ring_lib"),
    ]


def test_no_file_means_no_library(tmp_path):
    assert load_library(str(tmp_path / "library.yaml")) == []


# ---- matching ------------------------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "topic,expected",
    [
        (E1, ["DPDK rte_ring"]),
        (E2, []),
        (E3, []),
        (E4, ["STM32F4"]),  # «STM32» names the family: a prefix of STM32F4
        (E5, []),
        (E6, []),
        ("STM32F407 timers and DMA", ["STM32F4"]),  # a part number of the family
        ("STM32F411 power modes", ["STM32F4"]),
        ("STM32H7 SPI controller", []),  # another family
        ("STM32H743 clocks", []),
        ("ring buffers in the kernel", []),  # «ring» alone is not «rte_ring»
        ("DPDK memory pools", ["DPDK rte_ring"]),  # the vendor word alone matches the entry
    ],
)
def test_topics_match_the_entries_by_whole_words_and_family_prefixes(topic, expected):
    from app.domain.library import LibraryEntry

    entries = [
        LibraryEntry(match=["STM32F4"], files=["st/RM0090.pdf"], version="RM0090"),
        LibraryEntry(match=["DPDK", "rte_ring"], files=["dpdk/prog_guide_ring_lib.md"], version="prog_guide_ring_lib"),
    ]
    got = ["DPDK rte_ring" if e.match == ["DPDK", "rte_ring"] else "STM32F4" for e in matched_entries(topic, entries)]
    assert got == expected


def test_a_short_word_is_never_a_prefix_match():
    assert topic_matches("STM is a family", ["STM32F4"]) is False  # «stm» is shorter than 5 characters
    assert topic_matches("rte ring", ["rte_ring"]) is False


# ---- the plan of a run ---------------------------------------------------------------------------------------------------------------------------------------


def test_the_web_run_on_a_matched_topic_goes_to_hybrid_with_the_library_files_only(tmp_path):
    _library(tmp_path)
    (tmp_path / "my_notes.txt").write_text("the user's own note")
    plan = resolve(E4, "web", load_library(str(tmp_path / "library.yaml")), str(tmp_path))
    assert plan.report_source == "hybrid"
    assert plan.document_files == [f"{LIBRARY_DIR}/st/RM0090.pdf"]  # the user's note is not in a web run
    assert plan.library == {"version": "RM0090", "files": [f"{LIBRARY_DIR}/st/RM0090.pdf"], "missing": [], "matched": [["STM32F4"]]}


def test_a_local_run_gets_the_library_files_added_to_the_users_documents(tmp_path):
    _library(tmp_path)
    (tmp_path / "my_notes.txt").write_text("the user's own note")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "chapter.md").write_text("# chapter")
    plan = resolve(E4, "local", load_library(str(tmp_path / "library.yaml")), str(tmp_path))
    assert plan.report_source == "local"
    assert set(plan.document_files) == {"my_notes.txt", os.path.join("test", "chapter.md"), f"{LIBRARY_DIR}/st/RM0090.pdf"}


def test_a_hybrid_run_on_a_matched_topic_keeps_its_source_and_adds_the_files(tmp_path):
    _library(tmp_path)
    (tmp_path / "my_notes.txt").write_text("note")
    plan = resolve(E4, "hybrid", load_library(str(tmp_path / "library.yaml")), str(tmp_path))
    assert plan.report_source == "hybrid" and f"{LIBRARY_DIR}/st/RM0090.pdf" in plan.document_files and "my_notes.txt" in plan.document_files


def test_a_missing_file_is_listed_and_the_run_stays_as_the_user_chose_it(tmp_path):
    _library(tmp_path, present=())
    plan = resolve(E4, "web", load_library(str(tmp_path / "library.yaml")), str(tmp_path))
    assert plan.report_source == "web" and plan.document_files is None
    assert plan.library["missing"] == [f"{LIBRARY_DIR}/st/RM0090.pdf"] and plan.library["files"] == []
    assert plan.library["version"] == "RM0090"


def test_an_unmatched_topic_changes_nothing_and_the_library_folder_is_not_a_document_of_a_local_run(tmp_path):
    _library(tmp_path)
    (tmp_path / "my_notes.txt").write_text("note")
    plan = resolve(E2, "web", load_library(str(tmp_path / "library.yaml")), str(tmp_path))
    assert plan.report_source == "web" and plan.document_files is None and plan.library is None
    local = resolve(E2, "local", load_library(str(tmp_path / "library.yaml")), str(tmp_path))
    assert local.report_source == "local" and local.document_files == ["my_notes.txt"] and local.library is None


def test_the_users_documents_leave_out_the_library_folder_and_the_yaml(tmp_path):
    _library(tmp_path)
    (tmp_path / "a.md").write_text("a")
    (tmp_path / ".gitkeep").write_text("")
    assert user_documents(str(tmp_path)) == ["a.md"]


# ---- payload and the card -------------------------------------------------------------------------------------------------------------------------------------


def _req(source: str) -> ResearchRequest:
    return ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query=E4, report_source=source)


def test_the_payload_carries_the_run_source_the_files_and_the_library_block(tmp_path):
    _library(tmp_path)
    plan = resolve(E4, "web", load_library(str(tmp_path / "library.yaml")), str(tmp_path))
    payload = _req("web").to_gptr_payload({"id": "hardware"}, "english", plan=plan)
    assert payload["report_source"] == "hybrid"
    assert payload["headers"]["document_files"] == [f"{LIBRARY_DIR}/st/RM0090.pdf"]
    assert payload["headers"]["library"]["version"] == "RM0090"


def test_a_payload_without_a_plan_is_as_before():
    payload = _req("web").to_gptr_payload({"id": "hardware"}, "english")
    assert payload["report_source"] == "web" and "document_files" not in payload["headers"] and "library" not in payload["headers"]


def test_the_card_has_the_library_line_when_a_library_block_is_there():
    text = format_yaml_metadata(
        query=E4, profile="hardware", tone="Objective", language="english", report_type="research_report", date="2026-10-17",
        models={"smart": "gemma4:12b"}, sources_count=3, duration_seconds=60,
        quality={"library": {"version": "RM0090", "files": [], "missing": []}},
    )
    assert 'library: "RM0090"' in text
    plain = format_yaml_metadata(
        query=E4, profile="hardware", tone="Objective", language="english", report_type="research_report", date="2026-10-17",
        models={"smart": "gemma4:12b"}, sources_count=3, duration_seconds=60, quality={},
    )
    assert "library:" not in plain
