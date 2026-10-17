"""MP-40: facts are checked against the sources the sentence cites; R-3.1: family codes behind the STM32 prefix."""

from __future__ import annotations

from app.domain.grounding import (
    FactType,
    annotate_report_with_grounding,
    block_bodies,
    code_block_identifiers,
    is_fact_in_context,
    report_units,
    source_texts,
    strip_grounding_annotations,
    verify_grounding,
)

SMAP = {1: "https://a.example.org/spi", 2: "https://b.example.org/dma", 3: "https://c.example.org/other"}


def ctx(numbered: bool = True) -> str:
    def head(n: int) -> str:
        return f"[{n}] Source: {SMAP[n]} | Tier: primary | Type: docs" if numbered else f"Source: {SMAP[n]}"

    return "\n\n".join([
        f"{head(1)}\nTitle: SPI\nContent: The SPE bit enables the peripheral. The BR field divides the clock: 84 MHz by 16 gives 5.25 MHz. CR1 holds MSTR.",
        f"{head(2)}\nTitle: DMA\nContent: TXDMAEN enables the transmit DMA. The offset 0x040C holds the data register DR. 10 bytes are moved.",
        f"{head(3)}\nTitle: Other\nContent: The CRCEN bit turns the CRC unit on; the unit takes 14% of the area.",
    ])


def run(report: str, numbered: bool = True, smap=SMAP):
    return verify_grounding(report, ctx(numbered), smap)


# ---- parsing --------------------------------------------------------------------------------------------------------------------


def test_source_texts_by_url_for_numbered_and_unnumbered_headers():
    for numbered in (True, False):
        texts = source_texts(ctx(numbered), SMAP)
        assert set(texts) == {1, 2, 3} and "SPE bit" in texts[1] and "TXDMAEN" in texts[2] and "Source:" not in texts[1]


def test_block_bodies_drop_the_header_lines():
    assert "https://a.example.org" not in block_bodies(ctx())


def test_units_are_sentences_and_table_rows_and_a_leading_citation_goes_back():
    text = "The SPE bit enables it [1]. Next sentence here.\n| BR | divider [1] |\n```c\nX = 1; [9]\n```\nTail sentence. [2]"
    units = report_units(text)
    assert units[0].startswith("The SPE bit") and "[1]" in units[0]
    assert any(u.startswith("| BR") for u in units)
    assert not any("X = 1" in u for u in units)
    assert units[-1].endswith("[2]") and units[-1].startswith("Tail sentence.")


# ---- classes --------------------------------------------------------------------------------------------------------------------


def test_fact_in_the_cited_source_is_grounded_by_cited():
    r = run("The `SPE` bit enables the peripheral [1].")
    assert r.mode == "cited" and r.grounded_by_cited == ["SPE"] and r.ungrounded_facts == [] and r.grounded_elsewhere == []


def test_fact_in_another_source_is_grounded_elsewhere_and_counts_as_verified():
    r = run("The `TXDMAEN` bit enables the transmit DMA [1].")
    assert r.grounded_elsewhere == ["TXDMAEN"] and r.ungrounded_facts == [] and "TXDMAEN" in r.verified_facts


def test_fact_nowhere_is_ungrounded():
    r = run("The `cken` bit gates the clock [1].")
    assert r.ungrounded_facts == ["cken"] and r.grounded_elsewhere == []


def test_any_of_several_cited_sources_is_enough():
    r = run("The `TXDMAEN` bit [1][2] and CRCEN [1, 3].")
    assert r.grounded_by_cited == ["TXDMAEN", "CRCEN"] and r.grounded_elsewhere == []


def test_row_anchor_is_not_required_for_a_cited_number():
    """C5 asked for CR1 within 200 characters of the number; the cited source says it in prose far from CR1."""
    context = ctx().replace("84 MHz by 16 gives 5.25 MHz.", "84 MHz by 16 gives 5.25 MHz." + " filler" * 80 + ".")
    report = "| CR1 | BR sets the baud rate: 5.25 MHz from 84 MHz [1] |"
    assert verify_grounding(report, context, SMAP).ungrounded_facts == []
    # the same row without a citation keeps the old rule (anchor CR1 within 200 characters), counted apart
    old = verify_grounding(report.replace(" [1]", "") + "\nThe `SPE` bit [1].", context, SMAP)
    assert "5.25 MHz" in old.uncited_facts and "5.25 MHz" in old.ungrounded_facts


def test_offsets_found_in_another_source_are_check_citation_not_not_found():
    """The fixture of ce652nsn is not in the repository; its case: register offsets cited to the register-map source but written in the DMA one."""
    r = run("The data register DR is at offset 0x0C [1]. It moves 10 bytes [1].")
    r = run("The data register is at offset 0x040C [1]. It moves 10 bytes [1].")
    assert set(r.grounded_elsewhere) == {"0x040C", "10 bytes"} and r.ungrounded_facts == []


def test_percent_cited_to_the_wrong_source_is_check_citation():
    r = run("The unit takes 14% of the area [1].")
    assert r.grounded_elsewhere == ["14%"] and r.ungrounded_facts == []


def test_a_short_plain_word_found_elsewhere_is_not_a_citation_problem():
    r = run("| CRC | unit [1] |")
    assert r.grounded_elsewhere == [] and r.ungrounded_facts == []


def test_uncited_facts_are_checked_against_the_whole_context_and_counted_apart():
    r = run("The `SPE` bit enables it [1]. The `TXDMAEN` bit moves data. The `cken` bit is invented. It takes 10 bytes.")
    assert set(r.uncited_facts) >= {"TXDMAEN", "cken", "10 bytes"} and "SPE" not in r.uncited_facts
    assert r.ungrounded_facts == ["cken"]
    assert r.uncited_numbers == ["10 bytes"]


# ---- the old path -----------------------------------------------------------------------------------------------------------------


def test_without_a_source_map_the_whole_context_is_checked_as_before():
    r = verify_grounding("The `TXDMAEN` bit [1] and `cken` [1].", ctx(), None)
    assert r.mode == "whole" and r.ungrounded_facts == ["cken"] and r.grounded_elsewhere == [] and r.uncited_facts == []


def test_without_blocks_of_the_mapped_sources_or_citations_the_old_check_runs():
    assert verify_grounding("`cken` [1].", "plain text without headers", SMAP).mode == "whole"
    assert verify_grounding("The `SPE` bit and `cken`.", ctx(), SMAP).mode == "whole"


def test_old_fixtures_give_the_same_result_with_and_without_a_map_when_nothing_is_cited():
    report = "| MSTR | master | x |\n| cken | gate | y |"
    a = verify_grounding(report, ctx(), None)
    b = verify_grounding(report, ctx(), SMAP)
    assert (a.ungrounded_facts, a.verified_facts) == (b.ungrounded_facts, b.verified_facts)


# ---- code blocks ----------------------------------------------------------------------------------------------------------------


def test_code_identifiers_come_with_the_citations_of_the_sentence_before_the_block():
    text = "Setup uses the CR1 register [1].\n```c\nx |= SPE | NOPE_BIT;\n```\nLater text [2].\n```\nTXDMAEN = 1\n```"
    assert code_block_identifiers(text) == [("SPE", [1]), ("NOPE_BIT", [1]), ("TXDMAEN", [2])]


def test_code_identifiers_not_found_go_to_the_banner_list_only():
    report = "Setup [1].\n```c\nx |= SPE | NOPE_BIT | TXDMAEN;\n```\nText [1]."
    r = run(report)
    assert r.code_ungrounded == ["NOPE_BIT"]  # SPE in [1]; TXDMAEN in another source: found, no complaint
    out = annotate_report_with_grounding(report, r.ungrounded_facts, elsewhere_facts=r.grounded_elsewhere, code_ungrounded=r.code_ungrounded)
    assert "code identifiers not found in the cited sources: `NOPE_BIT`" in out
    assert "```c\nx |= SPE | NOPE_BIT | TXDMAEN;\n```" in out  # nothing marked inside the block


# ---- banner and markers -------------------------------------------------------------------------------------------------------------


def test_banner_has_the_lists_and_the_text_only_the_two_markers():
    report = "The `TXDMAEN` bit [1]. The `cken` bit [1]. It takes 10 bytes."
    r = run(report)
    out = annotate_report_with_grounding(report, r.ungrounded_facts, elsewhere_facts=r.grounded_elsewhere, uncited_numbers=r.uncited_numbers)
    assert "1 values not found in the collected sources: `cken`" in out
    assert "1 values found in other sources than cited (check the citation) (marked in text): `TXDMAEN`" in out
    assert "1 uncited numbers" in out and "`10 bytes`" in out
    assert "`TXDMAEN` ⚠️[check citation]" in out or "`TXDMAEN`⚠️[check citation]" in out or "TXDMAEN` ⚠️[check citation]" in out
    assert "`cken` ⚠️[not found in sources]" in out
    assert "10 bytes ⚠️" not in out


def test_markers_and_banner_are_removed_idempotently():
    report = "The `TXDMAEN` bit [1]. The `cken` bit [1]."
    r = run(report)
    once = annotate_report_with_grounding(report, r.ungrounded_facts, elsewhere_facts=r.grounded_elsewhere)
    assert strip_grounding_annotations(once).strip() == report
    twice = annotate_report_with_grounding(once, r.ungrounded_facts, elsewhere_facts=r.grounded_elsewhere)
    assert twice == once


# ---- R-3.1 ----------------------------------------------------------------------------------------------------------------------------


def test_family_code_is_found_behind_the_stm32_prefix():
    context = "The STM32F401xE runs at 84 MHz; STM32F7xx has a faster SPI; STM32H743 too."
    for token in ("F401", "F7", "H7"):
        assert is_fact_in_context(token, FactType.REGISTER_BIT, context)
    assert not is_fact_in_context("F103", FactType.REGISTER_BIT, context)
    assert not is_fact_in_context("G4", FactType.REGISTER_BIT, "no family here, G48 neither")
