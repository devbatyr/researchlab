"""MP-43 (wave 5): the consistency of two runs - the diff of the fact sheets, the normalisation, the threshold, the counts, the file of a run,
the message after the second run - and MP-53: the note for a visual request (E1–E6 topics)."""

from __future__ import annotations

import json
from pathlib import Path

from app.domain.consistency import (
    MAX_ITEMS,
    THRESHOLD,
    compare,
    compare_runs,
    facts_of,
    load_facts,
    message_lines,
    normalize_text,
    normalize_value,
)
from app.domain.heuristics import VISUAL_NOTE, check_visual_request


def fact(aspect, claim, value="", source=1, quote="q"):
    return {"aspect": aspect, "claim": claim, "value": value, "unit": "", "source": source, "quote": quote}


# ---- normalisation and matching -------------------------------------------------------------------------------------------------------------------------


def test_claims_are_normalised_before_the_comparison():
    assert normalize_text("The ring: lock-free!  (RTS/HTS)") == "the ring lock free rts hts"
    assert normalize_text("sq_thread_idle") == "sq_thread_idle"  # the underscore stays
    assert normalize_value(" 18 MHz ") == normalize_value("18mhz") == "18mhz"


def test_the_same_fact_worded_differently_is_one_pair_with_the_same_value():
    first = [fact("lock-free mechanics", "The ring uses a head and tail index pair", "2")]
    second = [fact("lock-free mechanics", "The ring uses a head and tail index pairs", "2")]
    r = compare(first, second)
    assert r["counts"]["pairs"] == 1 and r["counts"]["agree"] == 1 and r["counts"]["value_mismatch"] == 0 and r["items"] == []


def test_a_different_value_of_the_same_fact_is_a_value_discrepancy():
    first = [fact("CR1", "BR[2:0] sets the baud rate divider", "fPCLK/2")]
    second = [fact("CR1", "BR[2:0] sets the baud rate divider", "fPCLK/4")]
    r = compare(first, second)
    assert r["counts"]["value_mismatch"] == 1
    assert r["items"] == [{"kind": "value", "aspect": "CR1", "claim": "BR[2:0] sets the baud rate divider",
                           "value_a": "fPCLK/2", "value_b": "fPCLK/4", "similarity": 1.0}]


def test_a_fact_in_one_run_only_is_listed_on_its_side():
    first = [fact("HTS", "HTS mode uses a head and tail sync")]
    second = [fact("HTS", "Completely unrelated sentence about the weather")]
    r = compare(first, second)
    kinds = [i["kind"] for i in r["items"]]
    assert r["counts"]["only_first"] == 1 and r["counts"]["only_second"] == 1
    assert kinds == ["only_first", "only_second"]


def test_facts_of_different_aspects_never_pair_up():
    r = compare([fact("RTS", "the same claim text")], [fact("HTS", "the same claim text")])
    assert r["counts"]["pairs"] == 0 and r["counts"]["only_first"] == 1 and r["counts"]["only_second"] == 1


def test_the_threshold_decides_the_pairing():
    assert THRESHOLD == 0.8
    first = [fact("a", "alpha beta gamma delta epsilon")]
    close = [fact("a", "alpha beta gamma delta epsilons")]  # ratio about 0.98
    far = [fact("a", "alpha beta zeta eta theta")]  # ratio about 0.5
    assert compare(first, close)["counts"]["pairs"] == 1
    assert compare(first, far)["counts"]["pairs"] == 0


def test_matching_is_one_to_one_and_the_best_pair_wins():
    first = [fact("a", "ring buffer size is power of two"), fact("a", "ring buffer size is power of two units")]
    second = [fact("a", "ring buffer size is power of two units")]
    r = compare(first, second)
    assert r["counts"]["pairs"] == 1 and r["counts"]["only_first"] == 1 and r["counts"]["only_second"] == 0


def test_empty_values_are_agreement_not_a_discrepancy():
    r = compare([fact("a", "claim one about rings", "")], [fact("a", "claim one about rings", "5")])
    assert r["counts"]["value_mismatch"] == 0 and r["counts"]["agree"] == 1


def test_items_are_capped_at_twenty_and_the_counts_are_not():
    first = [fact("a", f"unique claim number {i} about topic {i * 7}") for i in range(30)]
    r = compare(first, [])
    assert r["counts"]["only_first"] == 30 and len(r["items"]) == MAX_ITEMS


# ---- files and the run folder ---------------------------------------------------------------------------------------------------------------------------


def _sheets(*facts):
    return {"run_id": "x", "facts_count": len(facts), "sheets": [{"kind": "research_report", "facts": list(facts)}]}


def test_facts_are_read_from_every_sheet_of_a_facts_json():
    data = {"sheets": [{"facts": [fact("a", "one")]}, {"facts": [fact("b", "two")]}, {"facts": "garbage"}]}
    assert [f["claim"] for f in facts_of(data)] == ["one", "two"]
    assert facts_of({"sheets": []}) == []


def test_compare_runs_reads_the_first_folder_and_writes_the_block(tmp_path):
    outputs = tmp_path / "outputs"
    first_dir = outputs / "2026-10-17" / "10-00_topic_abc123"
    second_dir = outputs / "2026-10-17" / "11-00_topic_def456"
    first_dir.mkdir(parents=True)
    second_dir.mkdir(parents=True)
    (first_dir / "facts.json").write_text(json.dumps(_sheets(fact("CR1", "BR sets the divider", "fPCLK/2"))), encoding="utf-8")
    (second_dir / "facts.json").write_text(json.dumps(_sheets(fact("CR1", "BR sets the divider", "fPCLK/4"))), encoding="utf-8")
    block = compare_runs(str(outputs), "abc123", str(second_dir))
    assert block["repeat_of"] == "abc123" and block["counts"]["value_mismatch"] == 1 and block["threshold"] == THRESHOLD


def test_a_missing_facts_file_gives_an_error_block_and_never_raises(tmp_path):
    outputs = tmp_path / "outputs"
    (outputs / "d" / "t_abc").mkdir(parents=True)
    second = tmp_path / "second"
    second.mkdir()
    block = compare_runs(str(outputs), "abc", str(second))
    assert block["error"] and "items" not in block
    assert compare_runs(str(outputs), "nothere", str(second))["error"]


def test_load_facts_of_a_missing_file_is_none(tmp_path):
    assert load_facts(str(tmp_path / "facts.json")) is None


# ---- the message after the second run ----------------------------------------------------------------------------------------------------------------------


def test_the_message_has_the_counts_and_at_most_ten_lines():
    first = [fact("a", f"alpha claim {i} about the ring", str(i)) for i in range(25)]
    second = [fact("a", f"alpha claim {i} about the ring", str(i + 1)) for i in range(25)]
    lines = message_lines(compare(first, second))
    assert len(lines) <= 10
    assert lines[0].startswith("🔁 Второй прогон:") and "разное значение 25" in lines[0]
    assert lines[1].startswith("• значение:")


# ---- MP-53: the visual note ---------------------------------------------------------------------------------------------------------------------------------


E = {
    "E1": "DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers",
    "E2": "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms",
    "E3": "Raft consensus protocol: log replication, leader election and split-brain safety guarantees",
    "E4": "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams",
    "E5": "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms",
    "E6": "PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees",
}


def test_the_visual_note_fires_on_e4_and_not_on_e1_e2_e3_e5_e6():
    assert check_visual_request(E["E4"]) == VISUAL_NOTE == "ℹ️ модель не рисует; будет таблица/формула"
    for key in ("E1", "E2", "E3", "E5", "E6"):
        assert check_visual_request(E[key]) is None, key


def test_the_visual_words_are_whole_words_and_graph_database_is_accepted_as_a_match():
    assert check_visual_request("pinout and waveform of the bus") == VISUAL_NOTE
    assert check_visual_request("flowchart of the scheduler") is None  # not the word «chart»
    assert check_visual_request("graph database internals") == VISUAL_NOTE  # accepted: the note is only a hint


def test_the_visual_note_is_not_a_warning_in_the_handlers_source():
    src = (Path(__file__).resolve().parents[1] / "app" / "bot" / "handlers" / "config.py").read_text(encoding="utf-8")
    assert "visual = check_visual_request(query)" in src and "warnings.append(visual" not in src


def test_the_cli_has_the_repeat_option():
    cli = (Path(__file__).resolve().parents[2] / "scripts" / "cli_research.py").read_text(encoding="utf-8")
    assert '"--repeat-of"' in cli and "repeat_of=args.repeat_of" in cli
