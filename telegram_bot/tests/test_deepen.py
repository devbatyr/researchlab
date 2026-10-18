"""MP-50 (wave 5): deepening - the offer of aspects (the model and the fallback), the callback data, the child request and its parent_run_id,
the snapshot of the parent, the chain for /history, the keyboard, and the Detailed label."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from pathlib import Path

import pytest

from app.domain import deepen as dp
from app.domain.models import ResearchRequest
from app.services import deepen as svc

REPORT = """---
query: "PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees"
profile: "systems"
---

## Summary
text

## Coverage
| Aspect | Status | Sources |
|---|---|---|
| record format | covered | [1][2] |
| LSN | partial | [3] |
| checkpoints | not in sources | — |
| fsync durability guarantees | partial | [4] |
| extra one | not in sources | — |

## Conclusion
The end.

## References
- [1] https://www.postgresql.org/docs/a
- [3] https://www.postgresql.org/docs/b
"""


def _parent(outputs: Path, run_id: str) -> Path:
    folder = outputs / "2026-10-17" / f"10-00_PostgreSQL_WAL_internals_{run_id}"
    folder.mkdir(parents=True)
    (folder / "report.md").write_text(REPORT, encoding="utf-8")
    (folder / "facts.json").write_text(json.dumps({"sheets": [{"facts": [
        {"aspect": "LSN", "claim": "LSN is a 64-bit byte position", "value": "64", "unit": "bit", "source": 3, "quote": "a 64-bit LSN"},
        {"aspect": "checkpoints", "claim": "A checkpoint flushes dirty buffers", "value": "", "unit": "", "source": 1, "quote": "flushes dirty buffers"},
    ]}]}), encoding="utf-8")
    (folder / "trace.json").write_text(json.dumps({"content": {"source_map": {"1": "https://www.postgresql.org/docs/a", "3": "https://www.postgresql.org/docs/b"}}}), encoding="utf-8")
    return folder


# ---- callback data ---------------------------------------------------------------------------------------------------------------------------------------


def test_the_callback_data_is_the_run_id_and_an_index_and_never_longer_than_64_bytes():
    data = dp.deepen_callback("ab12cd34", 3)
    assert data == "dp:ab12cd34:3" and len(data.encode()) <= 64
    assert dp.parse_deepen_callback(data) == ("ab12cd34", 3)
    with pytest.raises(ValueError):
        dp.deepen_callback("x" * 80, 0)


@pytest.mark.parametrize("bad", ["repeat_critical_ab12cd34", "dp:", "dp:ab12cd34:x", "dp:ab 12:1", "", "dp:ab12cd34:1 extra"])
def test_other_callback_data_is_not_a_deepen_button(bad):
    assert dp.parse_deepen_callback(bad) is None


def test_the_child_query_is_the_parent_topic_and_the_aspect():
    assert dp.child_query("PostgreSQL WAL internals:  record format", "LSN   and  checkpoints") == \
        "PostgreSQL WAL internals: record format: LSN and checkpoints"


# ---- the aspects offered -----------------------------------------------------------------------------------------------------------------------------------


def test_the_fallback_offers_the_partial_and_not_in_sources_aspects_of_coverage_at_most_four():
    assert dp.coverage_fallback(REPORT) == ["LSN", "checkpoints", "fsync durability guarantees", "extra one"]
    assert dp.coverage_fallback("## Conclusion\nno table") == []


def test_the_model_offer_is_used_when_it_answers(monkeypatch):
    async def ask(prompt, base_url, model, timeout_s):
        assert "COVERAGE:" in prompt and "FACTS:" in prompt
        return ["WAL segment size", "LSN wraparound", "wal segment size"]  # the repeat is dropped

    monkeypatch.setattr(svc, "_ask", ask)
    aspects, source = asyncio.run(svc.suggest_aspects(REPORT, [{"aspect": "LSN", "claim": "c"}], "http://x", "m"))
    assert source == "model" and aspects == ["WAL segment size", "LSN wraparound"]


def test_the_coverage_fallback_is_used_when_the_model_fails(monkeypatch):
    async def ask(*a, **k):
        raise RuntimeError("model down")

    monkeypatch.setattr(svc, "_ask", ask)
    aspects, source = asyncio.run(svc.suggest_aspects(REPORT, [], "http://x", "m"))
    assert source == "coverage" and aspects == ["LSN", "checkpoints", "fsync durability guarantees", "extra one"]


def test_no_offer_when_the_model_fails_and_there_is_no_coverage(monkeypatch):
    async def ask(*a, **k):
        raise RuntimeError("model down")

    monkeypatch.setattr(svc, "_ask", ask)
    assert asyncio.run(svc.suggest_aspects("## Conclusion\nx", [], "http://x", "m")) == ([], "none")


# ---- the child run and its parent ----------------------------------------------------------------------------------------------------------------------------


def test_the_snapshot_of_the_parent_is_a_document_of_the_child_with_its_facts_and_sources(tmp_path):
    outputs = tmp_path / "outputs"
    _parent(outputs, "parent01")
    rel = dp.write_parent_snapshot(str(outputs), "child001", "parent01")
    assert rel == "../outputs/deepen/child001/parent_snapshot.md"
    text = (outputs / "deepen" / "child001" / "parent_snapshot.md").read_text(encoding="utf-8")
    assert "Topic of the parent: PostgreSQL WAL internals" in text
    assert "LSN: LSN is a 64-bit byte position = 64 bit (source [3])" in text
    assert "- [1] https://www.postgresql.org/docs/a" in text and "- [3] https://www.postgresql.org/docs/b" in text


def test_no_snapshot_when_the_parent_has_no_folder(tmp_path):
    assert dp.write_parent_snapshot(str(tmp_path / "outputs"), "child002", "nothere") is None


def test_the_child_request_carries_its_parent_run_id_in_the_request_json():
    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="q: LSN", report_source="hybrid", parent_run_id="parent01")
    assert dataclasses.asdict(req)["parent_run_id"] == "parent01"
    plain = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="q")
    assert dataclasses.asdict(plain)["parent_run_id"] is None


# ---- /history: the chain -------------------------------------------------------------------------------------------------------------------------------------


def test_the_history_shows_a_parent_then_its_children_under_it():
    runs = [("p1", None, "parent"), ("x9", None, "other"), ("c1", "p1", "child1"), ("c2", "p1", "child2"), ("g1", "c1", "grandchild"),
            ("o1", "missing", "orphan")]
    order = dp.chain_order(runs)
    assert order == [("parent", 0), ("child1", 1), ("grandchild", 2), ("child2", 1), ("other", 0), ("orphan", 0)]


def test_a_cycle_in_the_data_does_not_hang_the_history():
    order = dp.chain_order([("a", "b", "A"), ("b", "a", "B")])
    assert sorted(o for o, _ in order) == ["A", "B"]


# ---- the keyboard and the labels -------------------------------------------------------------------------------------------------------------------------------


def test_the_deepen_buttons_have_short_callback_data_and_the_aspect_in_the_text():
    from app.bot.keyboards import get_deepen_keyboard

    kb = get_deepen_keyboard("ab12cd34", ["LSN", "a very long aspect name that goes well beyond forty characters in the button text"])
    buttons = [b for row in kb.inline_keyboard for b in row]
    assert [b.callback_data for b in buttons] == ["dp:ab12cd34:0", "dp:ab12cd34:1"]
    assert buttons[0].text == "🔎 Углубить: LSN" and len(buttons[1].text) <= len("🔎 Углубить: ") + 40
    assert get_deepen_keyboard("ab12cd34", []) is None


def test_the_detailed_report_is_marked_experimental_in_the_configurator():
    from app.bot.keyboards import REPORT_MODES

    labels = dict(REPORT_MODES)
    assert labels["detailed_report"] == "Детальный (экспериментальный)"
    assert labels["research_report"] == "Краткий"


def test_the_cli_has_the_deepen_options():
    cli = (Path(__file__).resolve().parents[2] / "scripts" / "cli_research.py").read_text(encoding="utf-8")
    assert '"--deepen-of"' in cli and '"--aspect"' in cli and "parent_run_id=args.deepen_of" in cli
