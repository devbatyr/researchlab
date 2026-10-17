"""MP-51 (wave 5): the report card - one Telegram message from the saved reports of the Б5 series (fixtures), a report without sections,
escaping, the plain-text path, the library line and the judge line."""

from __future__ import annotations

import glob
from pathlib import Path

import pytest

from app.domain.card import CARD_MAX, CARD_TARGET, build_card, parse_frontmatter, render_html, render_plain

FIXTURES = Path(__file__).parent / "fixtures" / "cards"
SERIES_B5 = ["g3hwfk5o", "qngisr7f", "q5uwx3df", "v3jh2zok", "d3noddvc", "uerx2pah"]


def _report(run_id: str) -> str:
    return (FIXTURES / f"{run_id}.md").read_text(encoding="utf-8")


def _with_quality(report: str, extra: str) -> str:
    """The report with one more line in its `quality:` block (the same shape the runner writes)."""
    head, _, rest = report.partition("\n---\n")
    return head + "\n" + extra + "\n---\n" + rest


@pytest.mark.parametrize("run_id", SERIES_B5)
def test_every_saved_report_of_the_b5_series_gives_a_card_within_the_limit_with_all_fields(run_id):
    html_text = render_html(build_card(_report(run_id)))
    assert len(html_text) <= CARD_TARGET <= CARD_MAX
    for label in ("Карточка отчёта", "Выводы", "Not in sources", "Покрытие аспектов", "Источники", "Судья", "⏱"):
        assert label in html_text, label
    assert "[" not in html_text.split("Источники")[0] or "[1]" not in html_text  # no citation tails in the findings


def test_the_numbers_of_the_card_come_from_the_report_sections():
    card = build_card(_report("g3hwfk5o"))
    assert (card.covered, card.partial, card.not_count) == (2, 0, 0)  # the Coverage table: two aspects, both covered
    assert card.tiers is not None and sum(card.tiers) > 0
    assert card.duration_s == 161
    assert card.has_conclusion and card.has_coverage
    assert len(card.findings) <= 5 and all("[" not in f for f in card.findings)
    assert card.weak == [14]  # the weak source from the head (MP-42)
    assert card.judge_unsupported is None  # the judge is off in this report: «—»
    assert "Судья: —" in render_plain(card)


def test_the_gaps_give_the_not_stated_lines_at_most_five():
    report = _report("g3hwfk5o")
    bullets = "\n".join(f"*   Not stated in the collected sources: item {i}" for i in range(8))
    card = build_card(report.replace("## Gaps in the sources\n", "## Gaps in the sources\n" + bullets + "\n", 1))
    assert len(card.not_stated) == 5 and all("Not stated" in g for g in card.not_stated)


def test_a_report_without_sections_gives_a_card_without_an_error():
    card = build_card("Just one paragraph of text about the topic, no headings at all.")
    text = render_html(card)
    assert "раздела Conclusion нет" in text and "раздела Coverage нет" in text and "раздела References нет" in text
    assert card.findings == [] and card.has_conclusion is False
    assert render_plain(card).startswith("📋 Карточка отчёта")


def test_a_report_with_an_empty_conclusion_gives_no_findings_and_no_error():
    card = build_card("## Summary\ntext [1]\n\n## Conclusion\n\n## References\n- [1] https://doc.dpdk.org/x\n")
    assert card.findings == [] and card.has_conclusion is True
    assert card.tiers == (1, 0, 0)


def test_every_value_is_escaped_in_the_html_card():
    report = _report("g3hwfk5o").replace("DPDK rte_ring ring buffer architecture", "<script>alert('x') & \"y\"</script> DPDK", 1)
    text = render_html(build_card(report))
    assert "<script>" not in text and "&lt;script&gt;" in text and "&amp;" in text


def test_the_plain_text_path_has_no_markup_and_keeps_every_field():
    card = build_card(_report("d3noddvc"))
    plain = render_plain(card)
    assert "<b>" not in plain and "&quot;" not in plain
    for label in ("Выводы", "Not in sources", "Покрытие аспектов", "Источники", "Судья"):
        assert label in plain
    assert len(plain) <= CARD_MAX


def test_the_library_line_is_on_the_card_when_the_report_has_a_library_block():
    report = _with_quality(_report("g3hwfk5o"), '  library: {"version": "RM0090", "files": ["library/st/RM0090.pdf"], "missing": []}')
    card = build_card(report)
    assert card.library == "RM0090"
    assert "📚 Library: RM0090" in render_html(card)
    assert "📚 Library" not in render_html(build_card(_report("g3hwfk5o")))


def test_the_judge_count_shows_when_the_judge_is_on():
    report = _with_quality(_report("g3hwfk5o"), "  judge_unsupported: 2")
    assert "Судья: unsupported: 2" in render_plain(build_card(report))


def test_stale_sources_are_listed_when_there_are_some():
    report = _with_quality(_report("g3hwfk5o"), '  stale_sources: [{"n": 3, "url": "https://old.example/x", "version": "1.0"}]')
    assert "Устаревшие: [3]" in render_plain(build_card(report))


def test_the_frontmatter_is_read_into_scalars_and_the_quality_block():
    fm = parse_frontmatter(_report("uerx2pah"))
    assert fm["profile"] == "systems" and fm["duration_seconds"] > 0
    assert isinstance(fm["quality"], dict) and "coverage_pct" in fm["quality"]


@pytest.mark.parametrize("path", sorted(glob.glob(str(FIXTURES / "*.md"))))
def test_each_fixture_card_is_a_plain_text_card_too(path):
    card = build_card(Path(path).read_text(encoding="utf-8"))
    assert len(render_plain(card)) <= CARD_MAX
