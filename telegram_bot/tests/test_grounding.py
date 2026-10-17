import json
from pathlib import Path

import pytest

from app.domain.grounding import (
    FactType,
    annotate_report_with_grounding,
    ensure_sources_section,
    extract_verifiable_facts,
    is_fact_in_context,
    strip_grounding_annotations,
    verify_grounding,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "reports"


def test_mandatory_targets_in_historical_reports():
    """Verify that fact extractor detects all 7 target tokens on raw markdown of bvj7whpl and ptqvhalj.

    Target tokens: I2C_CLK, I2C_TIMING, 0x30200C00, TXP, DMAR, TXCIE, cken.
    """
    esp_path = FIXTURES_DIR / "bvj7whpl_report.md"
    stm_path = FIXTURES_DIR / "ptqvhalj_report.md"

    # Fallback to repo outputs if fixtures are somehow moved
    if not esp_path.exists():
        repo_esp = list(Path("/home/arendator/workspace/repos/researchlab/outputs/2026-10-10").glob("*bvj7whpl/report.md"))
        if repo_esp:
            esp_path = repo_esp[0]

    if not stm_path.exists():
        repo_stm = list(Path("/home/arendator/workspace/repos/researchlab/outputs/2026-10-10").glob("*ptqvhalj/report.md"))
        if repo_stm:
            stm_path = repo_stm[0]

    assert esp_path.exists(), f"ESP32 report not found: {esp_path}"
    assert stm_path.exists(), f"STM32 report not found: {stm_path}"

    with open(esp_path, "r", encoding="utf-8") as f:
        esp_text = f.read()

    with open(stm_path, "r", encoding="utf-8") as f:
        stm_text = f.read()

    esp_facts = {token for token, _ in extract_verifiable_facts(esp_text)}
    stm_facts = {token for token, _ in extract_verifiable_facts(stm_text)}

    # Target tokens
    assert "0x30200C00" in esp_facts, "0x30200C00 must be extracted from bvj7whpl"
    assert "I2C_CLK" in esp_facts, "I2C_CLK must be extracted from bvj7whpl"
    assert "I2C_TIMING" in esp_facts, "I2C_TIMING must be extracted from bvj7whpl"

    assert "TXP" in stm_facts, "TXP must be extracted from ptqvhalj"
    assert "DMAR" in stm_facts, "DMAR must be extracted from ptqvhalj"
    assert "TXCIE" in stm_facts, "TXCIE must be extracted from ptqvhalj"
    assert "cken" in stm_facts, "cken must be extracted from ptqvhalj"


def test_b1_table_cells_do_not_extract_lowercase_words():
    """Rule B1: Table cells must not extract regular lowercase English words."""
    md = """
| Бит | Описание | Функция |
|-----|----------|---------|
| MSTR | Master mode | Sets master mode |
| cken | DMA request (inhibit polarity) | Generates DMA request |
| `custom_bit` | Some bit | Notes on properly synchronized modes |
"""
    facts = {token for token, _ in extract_verifiable_facts(md)}

    # Identifiers extracted
    assert "MSTR" in facts
    assert "cken" in facts
    assert "custom_bit" in facts

    # English lowercase words ignored
    assert "inhibit" not in facts
    assert "polarity" not in facts
    assert "properly" not in facts
    assert "synchronized" not in facts
    assert "modes" not in facts


def test_b2_b3_measurements_normalization_and_units():
    """Rules B2 and B3: Thousands separators, Cyrillic lookalikes, base unit conversion, perf units."""
    # Thousands separator in context
    context = (
        "Base clock is 100000 Hz. Max speed is 400 kHz. "
        "Filter count is glitch_ignore_cnt = 7 clock cycles. "
        "Throughput reaches 10 Mpps and 50 ops/s at 2.5 cycles/op. Error rate 0.01%."
    )

    # Thousands separators + Russian unit -> matches 100000 Hz in context
    assert is_fact_in_context("100 000 Гц", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("100,000 Hz", FactType.MEASUREMENT, context) is True

    # Frequency conversion: 400 000 Гц matches 400 kHz
    assert is_fact_in_context("400 000 Гц", FactType.MEASUREMENT, context) is True

    # Countable unit proximity rule: 7 тактов near glitch_ignore_cnt
    assert is_fact_in_context("7 тактов", FactType.MEASUREMENT, context, nearby_identifiers=["glitch_ignore_cnt"]) is True

    # Cyrillic lookalikes in units
    assert is_fact_in_context("10 Мpps", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("50 ops/s", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("2.5 cycles/op", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("0.01%", FactType.MEASUREMENT, context) is True


def test_b4_annotation_first_occurrence_and_brackets():
    """Rule B4: Only first occurrence marked, bracket bit-slices not broken, top banner lists facts."""
    report = """# Тестовый отчет
В таблице ниже показаны поля:
| Бит | Описание |
|-----|----------|
| BR[2:0] | Делитель (BR=0, BR=1) |
| DS[3:0] | Длина данных (DS=0) |
"""
    ungrounded = ["BR", "DS"]
    annotated = annotate_report_with_grounding(report, ungrounded)

    # Top banner lists ungrounded facts in backticks (English, E4)
    assert "> ⚠️ **Fact check:** 2 values not found in the collected sources: `BR`, `DS`" in annotated

    # Brackets handled cleanly: `BR[2:0] ⚠️...`, NOT `BR ⚠️...[2:0]`
    assert "BR[2:0] ⚠️[not found in sources]" in annotated
    assert "DS[3:0] ⚠️[not found in sources]" in annotated
    assert "BR ⚠️[not found in sources][2:0]" not in annotated

    # Only first occurrence marked: (BR=0, BR=1) inside the row must remain unannotated
    assert "(BR=0, BR=1)" in annotated
    assert annotated.count("⚠️[not found in sources]") == 2


def test_b5_baseline_regression_fixtures():
    """Rule B5: Regression tests on the 3 real baseline reports and their contexts.

    Assert marked: cken, MSTR, SSM, CPHA.
    Assert NOT marked: polarity, inhibit, properly, synchronized, 100 000 Гц, 7 тактов.
    Assert extracted: 1 Мbps.
    """
    for fname in ["utuglsa3", "fyzch24f", "gwk7z5af"]:
        assert (FIXTURES_DIR / f"{fname}_report.md").exists(), f"Missing fixture {fname}_report.md"
        assert (FIXTURES_DIR / f"{fname}_trace.json").exists(), f"Missing fixture {fname}_trace.json"

    # 1. STM32: utuglsa3
    with open(FIXTURES_DIR / "utuglsa3_report.md", "r", encoding="utf-8") as f:
        stm_report = strip_grounding_annotations(f.read())
    with open(FIXTURES_DIR / "utuglsa3_trace.json", "r", encoding="utf-8") as f:
        stm_trace = json.load(f)
    stm_ctx = "\n\n".join(stm_trace["content"]["context"])

    res_stm = verify_grounding(stm_report, stm_ctx)
    # Must be marked as ungrounded:
    assert "cken" in res_stm.ungrounded_facts, "cken must be marked in utuglsa3"
    # MP-44: MSTR, SSM, CPHA stand in this context as SPI_CR1_MSTR / SPI_CR1_SSM / SPI_CR1_CPHA (suffix after `_`): found, not marked
    # (before MP-44 they were marked: the fixture was written from the false positives of the substring-by-\b match)
    for token in ("MSTR", "SSM", "CPHA"):
        assert token not in res_stm.ungrounded_facts and token in res_stm.verified_facts, f"{token} is a segment of SPI_CR1_{token} in utuglsa3"

    # Must NOT be marked:
    assert "polarity" not in res_stm.ungrounded_facts, "polarity must not be marked"
    assert "inhibit" not in res_stm.ungrounded_facts, "inhibit must not be marked"

    # 2. ESP32: fyzch24f
    with open(FIXTURES_DIR / "fyzch24f_report.md", "r", encoding="utf-8") as f:
        esp_report = strip_grounding_annotations(f.read())
    with open(FIXTURES_DIR / "fyzch24f_trace.json", "r", encoding="utf-8") as f:
        esp_trace = json.load(f)
    esp_ctx = "\n\n".join(esp_trace["content"]["context"])

    res_esp = verify_grounding(esp_report, esp_ctx)
    esp_extracted = {tok for tok, _ in extract_verifiable_facts(esp_report)}

    # Must be extracted:
    assert "1 Мbps" in esp_extracted, "1 Мbps must be extracted from fyzch24f"

    # Must NOT be marked as ungrounded:
    assert "100 000 Гц" not in res_esp.ungrounded_facts, "100 000 Гц must not be marked in fyzch24f"
    assert "7 тактов" not in res_esp.ungrounded_facts, "7 тактов must not be marked in fyzch24f"

    # 3. DPDK: gwk7z5af
    with open(FIXTURES_DIR / "gwk7z5af_report.md", "r", encoding="utf-8") as f:
        dpdk_report = strip_grounding_annotations(f.read())
    with open(FIXTURES_DIR / "gwk7z5af_trace.json", "r", encoding="utf-8") as f:
        dpdk_trace = json.load(f)
    dpdk_ctx = "\n\n".join(dpdk_trace["content"]["context"])

    res_dpdk = verify_grounding(dpdk_report, dpdk_ctx)

    # Must NOT be marked:
    assert "properly" not in res_dpdk.ungrounded_facts, "properly must not be marked in gwk7z5af"
    assert "synchronized" not in res_dpdk.ungrounded_facts, "synchronized must not be marked in gwk7z5af"


def test_unit_normalization():
    context = (
        "Operating voltage is 3.3V with bus frequency up to 400kHz. "
        "The filter handles glitches up to 20us. Pullup resistor is 4.7 kΩ."
    )

    # Russian/variant representations of facts that exist in context
    assert is_fact_in_context("3,3 В", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("3.3 V", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("400 кГц", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("400kHz", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("20 мкс", FactType.MEASUREMENT, context) is True
    assert is_fact_in_context("4.7 кОм", FactType.MEASUREMENT, context) is True

    # Facts not in context
    assert is_fact_in_context("50 МГц", FactType.MEASUREMENT, context) is False
    assert is_fact_in_context("1.8 В", FactType.MEASUREMENT, context) is False


def test_hex_and_register_verification():
    context = "ESP32 I2C base register is 0x3FF53000. Bits include I2C_CTR_REG and TIMEOUT."

    assert is_fact_in_context("0x3FF53000", FactType.HEX, context) is True
    assert is_fact_in_context("0x30200C00", FactType.HEX, context) is False
    assert is_fact_in_context("I2C_CTR_REG", FactType.REGISTER_BIT, context) is True
    assert is_fact_in_context("I2C_CLK", FactType.REGISTER_BIT, context) is False


def test_verify_grounding_calculation():
    report = """# Header
Базовый адрес `0x3FF53000`. Ложный адрес `0x30200C00`.
Регистр `I2C_CTR_REG` и выдуманный бит `I2C_CLK`.
Питание 3.3 В.
"""
    context = "I2C base is 0x3FF53000 with register I2C_CTR_REG at 3.3V."

    res = verify_grounding(report, context)
    assert res.total_facts == 5
    assert "0x3FF53000" in res.verified_facts
    assert "I2C_CTR_REG" in res.verified_facts
    assert "3.3 В" in res.verified_facts
    assert "0x30200C00" in res.ungrounded_facts
    assert "I2C_CLK" in res.ungrounded_facts
    assert "0x30200C00" in res.ungrounded_registers_hex
    assert "I2C_CLK" in res.ungrounded_registers_hex
    assert res.grounding_rate == 0.6


def test_annotate_report_with_grounding():
    report = """# Заголовок
Базовый адрес `0x30200C00` и бит `TXP`.
Подробности на https://st.com/docs/txp/manual.
"""
    ungrounded = ["0x30200C00", "TXP"]
    annotated = annotate_report_with_grounding(report, ungrounded)

    # Banner at top (English, E4)
    assert "> ⚠️ **Fact check:** 2 values not found in the collected sources:" in annotated
    # Marked tokens (English, E4)
    assert "`0x30200C00` ⚠️[not found in sources]" in annotated
    assert "`TXP` ⚠️[not found in sources]" in annotated
    # URL must remain clean
    assert "https://st.com/docs/txp/manual" in annotated
    assert "https://st.com/docs/txp ⚠️" not in annotated


def test_strip_grounding_annotations_legacy_and_english():
    """Verify strip_grounding_annotations removes both legacy Russian and English banners/markers."""
    sample_ru = (
        "> ⚠️ **Проверка фактов:** 1 значений не найдено в собранных источниках: `TXP` (подробности помечены в тексте).\n\n"
        "Бит `TXP` ⚠️[не найдено в источниках] активен.\n"
    )
    assert strip_grounding_annotations(sample_ru) == "Бит `TXP` активен.\n"

    sample_en = (
        "> ⚠️ **Fact check:** 1 values not found in the collected sources: `TXP` (marked in text).\n\n"
        "Bit `TXP` ⚠️[not found in sources] active.\n"
    )
    assert strip_grounding_annotations(sample_en) == "Bit `TXP` active.\n"


def test_ensure_sources_section_appends_when_missing():
    report = "# Заголовок\n\nТекст отчёта без раздела источников."
    sources = ["https://espressif.com/trm.pdf", "https://st.com/rm0008.pdf"]

    result = ensure_sources_section(report, sources)
    assert "## Sources (collected automatically)" in result
    assert "1. https://espressif.com/trm.pdf" in result
    assert "2. https://st.com/rm0008.pdf" in result


def test_ensure_sources_section_noop_when_present():
    report = "# Заголовок\n\nТекст отчёта.\n\n## Источники\n1. https://existing.org"
    sources = ["https://espressif.com/trm.pdf"]

    result = ensure_sources_section(report, sources)
    assert "## Sources (collected automatically)" not in result
    assert "https://existing.org" in result


def test_c4_function_extraction_and_bold_sources_section():
    """Rule C4: `func()`, `func(args)` -> function name; bold sources heading recognized."""
    report = """# Тестовый отчет
Вызывается функция `i2c_set_filter()` и `gpio_set_direction(pin, mode)`.
Также используется `valid_func()`.

**Ссылки**
1. https://example.com/manual
"""
    facts = dict(extract_verifiable_facts(report))
    assert "i2c_set_filter" in facts
    assert "gpio_set_direction" in facts
    assert "valid_func" in facts

    # Annotate report when i2c_set_filter is ungrounded
    annotated = annotate_report_with_grounding(report, ["i2c_set_filter"])
    assert "`i2c_set_filter()` ⚠️[not found in sources]" in annotated

    # Bold sources heading (**Ссылки**) must not produce duplicate sources section
    result_sources = ensure_sources_section(report, ["https://example.com/auto"])
    assert "## Sources (collected automatically)" not in result_sources
    assert "**Ссылки**" in result_sources

    # Check bold variant **Источники:**
    report_bold_colon = "Текст\n\n**Источники:**\n1. https://src.org"
    res_colon = ensure_sources_section(report_bold_colon, ["https://example.com/auto"])
    assert "## Sources (collected automatically)" not in res_colon

    # Check deduplication when both ## Ссылки and **Список литературы** exist
    report_dual = (
        "## Отчет\nСодержимое.\n\n"
        "## Ссылки\n1. https://ref1.org\n\n---\n\n"
        "**Список литературы**\n1. https://ref1.org\n"
    )
    res_dual = ensure_sources_section(report_dual, ["https://example.com/auto"])
    assert "**Список литературы**" not in res_dual
    assert "## Ссылки" in res_dual


def test_d3_sources_heading_levels_trap_and_dedup():
    """Rule D3: #{1,6} matching, trap headings preserved, second sources section cleanly removed."""
    # 1. Level 4 heading: #### Список использованных источников
    report_h4 = (
        "## Core Implementation\nRegister details here.\n\n"
        "#### Список использованных источников\n"
        "1. https://example.com/spec.pdf\n"
    )
    res_h4 = ensure_sources_section(report_h4, ["https://extra.com"])
    assert "## Sources (collected automatically)" not in res_h4
    assert "#### Список использованных источников" in res_h4

    # 2. Trap heading in middle of text: ## Ссылки на документацию
    report_trap = (
        "# Overview\nIntro text.\n\n"
        "## Ссылки на документацию\n"
        "Документация доступна в корпоративном репозитории.\n\n"
        "## Next Section\nMore details here.\n"
    )
    res_trap = ensure_sources_section(report_trap, ["https://auto.org/doc"])
    assert "## Ссылки на документацию" in res_trap
    assert "Документация доступна в корпоративном репозитории." in res_trap
    assert "## Next Section" in res_trap
    assert "More details here." in res_trap
    assert "## Sources (collected automatically)" in res_trap

    # 3. Duplicate sources heading with subsequent content preserved
    report_dual_with_appendix = (
        "## Main Architecture\nOverview details.\n\n"
        "## Sources\n1. https://s1.org\n\n"
        "### References\n1. https://s2.org\n\n"
        "## Appendix\nExtra engineering analysis.\n"
    )
    res_dual_app = ensure_sources_section(report_dual_with_appendix, ["https://extra.org"])
    assert "## Main Architecture" in res_dual_app
    assert "## Sources" in res_dual_app
    assert "### References" not in res_dual_app
    assert "## Appendix" in res_dual_app
    assert "Extra engineering analysis." in res_dual_app


def test_c5_short_hex_and_proximity():
    """Rule C5: short hex (< 3 digits) not verifiable; hex/measurement requires anchor proximity."""
    # Short hex like 0x00, 0x1 must not be extracted
    report = "Control Register = 0x00 по умолчанию, флаг 0x1, базовый адрес 0x3FF53000."
    facts = dict(extract_verifiable_facts(report))
    assert "0x00" not in facts
    assert "0x1" not in facts
    assert "0x3FF53000" in facts

    # Proximity check in context:
    # Anchor ESP32 in context must be within +- 200 chars of 0x3FF53000
    context_close = "Configuration for ESP32 controller at 0x3FF53000 is verified."
    context_far = "Unrelated chip config. " + ("A" * 300) + " Address is 0x3FF53000. " + ("B" * 300) + " Some mention of ESP32."

    assert is_fact_in_context("0x3FF53000", FactType.HEX, context_close, nearby_identifiers=["ESP32"]) is True
    assert is_fact_in_context("0x3FF53000", FactType.HEX, context_far, nearby_identifiers=["ESP32"]) is False


def test_p33_numbered_and_varied_sources_headings_from_real_runs():
    """P33: ensure_sources_section recognizes numbered headings and variants from real runs (pf6f5dk5, 7l6qfqyo)."""
    # 1. Heading from pf6f5dk5: ## 8. References
    report_pf = (
        "# STM32 Hardware SPI\n\n## 7. Conclusion\nFinal text.\n\n"
        "## 8. References\n[1] stm32_spi_specs.md (2026-10-11)\n"
    )
    res_pf = ensure_sources_section(report_pf, ["stm32_spi_specs.md"])
    assert "## Sources (collected automatically)" not in res_pf
    assert "## 8. References" in res_pf

    # 2. Heading from 7l6qfqyo: ## 7. Reference List
    report_ref_list = (
        "# STM32 Hardware SPI\n\n## 6. Conclusion\nFinal text.\n\n"
        "## 7. Reference List\n[1] stm32_spi_specs.md\n"
    )
    res_ref_list = ensure_sources_section(report_ref_list, ["stm32_spi_specs.md"])
    assert "## Sources (collected automatically)" not in res_ref_list
    assert "## 7. Reference List" in res_ref_list

    # 3. Heading from 7l6qfqyo: ## 8. Source Documents
    report_src_docs = (
        "# STM32 Hardware SPI\n\n## 6. Conclusion\nFinal text.\n\n"
        "## 8. Source Documents\nstm32_spi_specs.md\n"
    )
    res_src_docs = ensure_sources_section(report_src_docs, ["stm32_spi_specs.md"])
    assert "## Sources (collected automatically)" not in res_src_docs
    assert "## 8. Source Documents" in res_src_docs

    # 4. Heading: ## Sources and References
    report_src_and_refs = (
        "# STM32 Hardware SPI\n\n## 6. Conclusion\nFinal text.\n\n"
        "## Sources and References\n- doc.md\n"
    )
    res_src_and_refs = ensure_sources_section(report_src_and_refs, ["doc.md"])
    assert "## Sources (collected automatically)" not in res_src_and_refs
    assert "## Sources and References" in res_src_and_refs




# ---- MP-44: whole segments, noise dictionary, code blocks, units ------------------------------------------------------------


def _ungrounded(report: str, ctx: str) -> list:
    return verify_grounding(report, ctx).ungrounded_facts


def test_mp44_identifier_is_found_as_suffix_after_underscore():
    ctx = "#define STM32FX_SPI_CR1_SPE BIT(6)\n#define SPI_CR1_BIDIMODE BIT(15)"
    assert _ungrounded("The `SPE` bit and the `CR1_SPE` pair, `BIDIMODE` too.", ctx) == []


def test_mp44_identifier_is_found_as_prefix_before_underscore():
    assert _ungrounded("The `SPI_CR1` register.", "see SPI_CR1_SPE and SPI_CR1_MSTR") == []
    assert _ungrounded("The `STM32FX` family.", "STM32FX_SPI_CR1 BIT(1)") == []


def test_mp44_identifier_is_found_as_a_separate_token():
    assert _ungrounded("The `CPOL` bit.", "the CPOL bit selects the idle level") == []


def test_mp44_a_substring_is_not_a_match():
    ctx = "the SPEED is set; SPI_CR1_BAUDRATE; MSTRING"
    assert set(_ungrounded("`SPE` and `MSTR` and `BAUD`.", ctx)) == {"SPE", "MSTR", "BAUD"}
    assert not is_fact_in_context("SPE", FactType.REGISTER_BIT, ctx)


def test_mp44_regression_invented_identifiers_are_still_caught():
    ctx = "The SPI_CR1 register has BR, CPOL, CPHA and SPE. i2c_set_clock sets the speed. MSTR is not here."
    bad = _ungrounded("| cken | gate | x |\n| MSTR | master | y |\nUse `i2c_set_filter()` and `SPE`.", ctx.replace("MSTR is not here.", ""))
    assert {"cken", "MSTR", "i2c_set_filter"} <= set(bad) and "SPE" not in bad


@pytest.mark.parametrize("word", ["P99", "P50", "CAS", "NIC", "CQE", "SQE", "SPSC", "MPMC", "ARM64", "RFO", "SSD", "NVMe", "RAII", "GC", "x86_64", "Parameter", "Field"])
def test_mp44_noise_words_are_not_verifiable_facts(word):
    text = f"The p99 latency is low; `{word}` and {word.upper()} are used.\n\n| {word} | a | b |\n"
    assert word.upper() not in {t.upper() for t, _ in extract_verifiable_facts(text)}


def test_mp44_nothing_is_extracted_from_code_blocks():
    text = "Text.\n```c\nuint32_t x = 0xDEADBEEF; // SPE_BITS 12 MHz\nCRCNEXT = 5;\n```\nAfter the block `SPE` stays."
    facts = {t for t, _ in extract_verifiable_facts(text)}
    assert facts == {"SPE"}


def test_mp44_an_unclosed_code_block_runs_to_the_end():
    assert extract_verifiable_facts("```\nCRCNEXT 0xDEADBEEF") == []


def test_mp44_table_rule_rows_are_not_read():
    text = "| Bit | Name |\n|---|:---:|\n| 0 | `CPHA` |\n"
    assert {t for t, _ in extract_verifiable_facts(text)} == {"Bit", "CPHA"}  # `Bit`: first column of the header row (B1), as before


@pytest.mark.parametrize("report,ctx", [("clock of 5 MHZ", "clock of 5 mhz"), ("size 10 KB", "size 10 kb"), ("rate 10 mbps", "rate 10 MBPS"), ("1000 hz", "1000 HZ")])
def test_mp44_units_are_compared_without_case(report, ctx):
    assert _ungrounded(report, ctx) == []


def test_mp44_the_english_word_can_is_not_an_anchor():
    report = "Timeouts can be randomized (e.g., 150ms-300ms)."
    ctx = "typically 150ms-300ms for the election timeout, far from anything else " + "x" * 400 + " the CAN bus"
    assert _ungrounded(report, ctx) == []
    report_bus = "The CAN controller runs at 150ms."
    assert _ungrounded(report_bus, ctx) == ["150ms"]  # capitals: the bus is an anchor and is 400 characters away
