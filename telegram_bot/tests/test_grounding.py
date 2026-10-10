from pathlib import Path
import pytest

from app.domain.grounding import (
    FactType,
    annotate_report_with_grounding,
    ensure_sources_section,
    extract_verifiable_facts,
    is_fact_in_context,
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

    # Banner at top
    assert "> ⚠️ **Проверка фактов:** 2 значений не найдено в собранных источниках" in annotated
    # Marked tokens
    assert "`0x30200C00` ⚠️[не найдено в источниках]" in annotated
    assert "`TXP` ⚠️[не найдено в источниках]" in annotated
    # URL must remain clean
    assert "https://st.com/docs/txp/manual" in annotated
    assert "https://st.com/docs/txp ⚠️" not in annotated


def test_ensure_sources_section_appends_when_missing():
    report = "# Заголовок\n\nТекст отчёта без раздела источников."
    sources = ["https://espressif.com/trm.pdf", "https://st.com/rm0008.pdf"]

    result = ensure_sources_section(report, sources)
    assert "## Источники (собраны автоматически)" in result
    assert "1. https://espressif.com/trm.pdf" in result
    assert "2. https://st.com/rm0008.pdf" in result


def test_ensure_sources_section_noop_when_present():
    report = "# Заголовок\n\nТекст отчёта.\n\n## Источники\n1. https://existing.org"
    sources = ["https://espressif.com/trm.pdf"]

    result = ensure_sources_section(report, sources)
    assert "## Источники (собраны автоматически)" not in result
    assert "https://existing.org" in result
