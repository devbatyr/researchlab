"""MP-13: aspects of the topic and short pinned queries (all six experiment topics, a topic without a colon, hardware)."""

import pytest

from app.domain.models import ResearchRequest
from app.domain.profiles import get_profile
from app.domain.topic_aspects import component_tokens, hardware_pinned, parse_aspects

E = {
    "E1": "DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers",
    "E2": "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms",
    "E3": "Raft consensus protocol: log replication, leader election and split-brain safety guarantees",
    "E4": "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams",
    "E6": "PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees",
}


@pytest.mark.parametrize("key,expected", [
    ("E1", ["DPDK rte_ring lock-free single/multi producer-consumer mechanics", "DPDK rte_ring memory barriers"]),
    ("E2", ["Linux io_uring submission and completion queue ring buffers", "Linux io_uring zero-copy mechanisms"]),
    ("E3", ["Raft log replication", "Raft leader election", "Raft split-brain safety guarantees"]),
    ("E4", ["STM32 SPI CR1/CR2 registers", "STM32 SPI configuration bits", "STM32 SPI timing diagrams"]),
    ("E6", ["PostgreSQL WAL record format", "PostgreSQL WAL LSN", "PostgreSQL WAL checkpoints", "PostgreSQL WAL fsync durability guarantees"]),
])
def test_aspects_of_the_experiment_topics(key, expected):
    assert parse_aspects(E[key]) == expected


def test_a_topic_without_a_colon_has_no_aspects():
    assert parse_aspects("Linux eventfd counter and semaphore modes") == []
    assert parse_aspects("") == []


def test_aspects_are_capped_at_four_and_split_only_the_last_item_on_and():
    topic = "Raft protocol: a one, b two, c three, d four, e five and f six"
    assert len(parse_aspects(topic)) == 4
    assert parse_aspects("Raft protocol: x and y") == ["Raft x", "Raft y"]
    assert parse_aspects("Raft protocol: queue and stack ring, other thing") == ["Raft queue and stack ring", "Raft other thing"]


def test_non_ascii_topics_give_no_aspects_but_hardware_keeps_latin_tokens():
    topic = "Регистры контроллера SPI в STM32: настройка через CR1/CR2, биты управления"
    assert parse_aspects(topic) == []
    assert hardware_pinned(topic) == ["SPI STM32 reference manual"]


@pytest.mark.parametrize("key", list(E))
def test_pinned_for_hardware_is_short(key):
    pinned = hardware_pinned(E[key])
    assert len(pinned) == 1 and pinned[0].endswith("reference manual") and len(pinned[0].split()) <= 6


def test_component_tokens_prefer_name_like_words():
    assert component_tokens("DPDK rte_ring ring buffer architecture") == ["DPDK", "rte_ring"]
    assert component_tokens("lower case words only here") == ["lower", "case", "words"]
    assert component_tokens("STM32 hardware SPI controller specification") == ["STM32", "SPI"]


def test_payload_carries_aspects_for_all_profiles_and_a_single_pinned_for_hardware():
    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query=E["E4"], profile_id="hardware", report_type="research_report")
    h = req.to_gptr_payload(get_profile("hardware"), "english")["headers"]
    assert h["pinned_subqueries"] == ["STM32 SPI reference manual"]
    assert h["aspect_subqueries"] == ["STM32 SPI CR1/CR2 registers", "STM32 SPI configuration bits", "STM32 SPI timing diagrams"]
    s = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query=E["E3"], profile_id="systems", report_type="research_report")
    hs = s.to_gptr_payload(get_profile("systems"), "english")["headers"]
    assert "pinned_subqueries" not in hs and len(hs["aspect_subqueries"]) == 3
    plain = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="Linux eventfd mechanics", profile_id="systems")
    assert "aspect_subqueries" not in plain.to_gptr_payload(get_profile("systems"), "english")["headers"]
