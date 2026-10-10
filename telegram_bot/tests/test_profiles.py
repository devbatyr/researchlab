import re
import pytest
from app.domain.profiles import (
    DEFAULT_PROFILE_ID,
    PROFILE_ORDER,
    RESEARCH_PROFILES,
    VALID_TONES,
    build_universal_rules,
    get_all_profiles,
    get_profile,
    _load_raw_profiles,
)

PROFILES = ("systems", "hardware", "local_ai", "due_diligence", "general")
TONES = VALID_TONES
LANGUAGES = ("russian", "english")

EXPECTED_RECOMMENDED_TONES = {
    "systems": "Analytical",
    "hardware": "Objective",
    "local_ai": "Explanatory",
    "due_diligence": "Critical",
    "general": "Analytical",
}


def test_recommended_tones():
    for pid, expected_tone in EXPECTED_RECOMMENDED_TONES.items():
        p = get_profile(pid)
        assert p["recommended_tone"] == expected_tone, f"Profile {pid} recommended tone mismatch"


def test_get_all_profiles_order_and_count():
    profiles = get_all_profiles()
    assert len(profiles) == 5
    ids = [p["id"] for p in profiles]
    assert tuple(ids) == PROFILE_ORDER


def test_backwards_compatible_dict_access():
    assert len(RESEARCH_PROFILES) == 5
    assert "systems" in RESEARCH_PROFILES
    assert RESEARCH_PROFILES["systems"]["id"] == "systems"
    assert list(RESEARCH_PROFILES.keys()) == list(PROFILE_ORDER)

    # Test profiles.py root shim
    import profiles as root_profiles
    assert root_profiles.DEFAULT_PROFILE_ID == DEFAULT_PROFILE_ID
    assert "systems" in root_profiles.RESEARCH_PROFILES
    assert len(root_profiles.UNIVERSAL_ENGINEERING_RULES_RU) > 0
    assert len(root_profiles.UNIVERSAL_ENGINEERING_RULES_EN) > 0


@pytest.mark.parametrize("profile_id", PROFILES)
@pytest.mark.parametrize("tone", TONES)
@pytest.mark.parametrize("language", LANGUAGES)
def test_all_combinations_build_without_gaps_or_contradictions(profile_id: str, tone: str, language: str):
    p = get_profile(profile_id=profile_id, language=language, tone=tone)

    assert p["id"] == profile_id
    assert p["tone"] == tone
    assert p["language"] == language
    assert p["title"]
    assert p["agent_name"]
    assert p["role_prompt"]
    assert len(p["focus_areas"]) > 0

    sub_guidance = p["subquery_guidance"]
    assert sub_guidance, f"Empty subquery_guidance for {profile_id}/{tone}/{language}"
    assert "Tone Directive" in sub_guidance

    # P20: Subquery guidance must ALWAYS be in English (no Cyrillic characters)
    cyrillic_chars = re.findall(r"[\u0400-\u04FF]", sub_guidance)
    assert not cyrillic_chars, f"Found Cyrillic in subquery_guidance for {profile_id}/{tone}/{language}: {cyrillic_chars[:10]}"

    report_inst = p["report_instructions"]
    assert report_inst, f"Empty report_instructions for {profile_id}/{tone}/{language}"
    assert tone in report_inst

    # LaTeX formula support must be present
    assert "LaTeX" in report_inst or "latex" in report_inst.lower()

    # Verify tone-specific universal rule behavior
    if tone == "Objective":
        # Strict false balance prohibition should be disabled/altered for Objective
        if language == "russian":
            assert "ОБЪЕКТИВНАЯ СПЕЦИФИКАЦИЯ" in report_inst
            assert "ЗАПРЕТ «МНИМОЙ СИММЕТРИИ»" not in report_inst
        else:
            assert "OBJECTIVE SPECIFICATION" in report_inst
            assert "NO FALSE BALANCE" not in report_inst
    else:
        if language == "russian":
            assert "ЗАПРЕТ «МНИМОЙ СИММЕТРИИ»" in report_inst
        else:
            assert "NO FALSE BALANCE" in report_inst

    if tone == "Explanatory":
        assert "EXPLANATION PERMITTED" in report_inst

    # Specific constraints verification
    if profile_id == "hardware" and tone == "Objective":
        if language == "russian":
            assert "даташит" in report_inst.lower()
            assert "значение в источниках не найдено" in report_inst
        else:
            assert "datasheet" in report_inst.lower()
            assert "register value not found in verified sources" in report_inst

    if profile_id == "local_ai" and tone == "Analytical":
        if language == "russian":
            assert "таблиц" in report_inst.lower()
            assert "график" in report_inst.lower()
        else:
            assert "table" in report_inst.lower()
            assert "charts" in report_inst.lower() or "graph" in report_inst.lower()

    if profile_id == "due_diligence" and tone == "Analytical":
        if language == "russian":
            assert "датой" in report_inst.lower()
            assert "диапазон" in report_inst.lower()
        else:
            assert "date" in report_inst.lower()
            assert "range" in report_inst.lower()


def test_distinct_tone_directives_per_profile():
    for pid in PROFILES:
        guidances = set()
        instructions = set()
        for tone in TONES:
            p = get_profile(pid, language="russian", tone=tone)
            guidances.add(p["subquery_guidance"])
            instructions.add(p["report_instructions"])
        assert len(guidances) == len(TONES), f"Profile {pid} has duplicated subquery guidance across tones"
        assert len(instructions) == len(TONES), f"Profile {pid} has duplicated report instructions across tones"


def test_p18_profile_specific_report_requirements():
    """Verify each profile includes its specific requirements from 98309ed (P18)."""
    # Systems
    sys_ru = get_profile("systems", language="russian")["report_instructions"]
    sys_en = get_profile("systems", language="english")["report_instructions"]
    assert "первичные источники" in sys_ru
    assert "Latency P99" in sys_ru
    assert "Throughput Ceiling" in sys_ru
    assert "FFI vs Core Attribution" in sys_ru
    assert "net.ipv4.tcp_rmem" in sys_ru
    assert "primary sources" in sys_en
    assert "Latency P99" in sys_en

    # Hardware
    hw_ru = get_profile("hardware", language="russian")["report_instructions"]
    hw_en = get_profile("hardware", language="english")["report_instructions"]
    assert "таблицы конфигурации регистров" in hw_ru
    assert "TI, Espressif, NXP" in hw_ru
    assert "register configuration tables" in hw_en
    assert "datasheets (TI, Espressif, NXP)" in hw_en

    # Local AI
    ai_ru = get_profile("local_ai", language="russian")["report_instructions"]
    ai_en = get_profile("local_ai", language="english")["report_instructions"]
    assert "размера KV-кэша" in ai_ru
    assert "RTX 4090, Apple Silicon" in ai_ru
    assert "ArXiv" in ai_ru
    assert "KV cache VRAM" in ai_en
    assert "RTX 4090, Apple Silicon" in ai_en

    # Due Diligence
    dd_ru = get_profile("due_diligence", language="russian")["report_instructions"]
    dd_en = get_profile("due_diligence", language="english")["report_instructions"]
    assert "ПОЛНЫЙ ЗАПРЕТ на рекламные и спонсированные обзоры" in dd_ru
    assert "Сводная таблица критических уязвимостей узлов" in dd_ru
    assert "STRICT BAN on sponsored and affiliate marketing reviews" in dd_en
    assert "Summary matrix of critical component vulnerabilities" in dd_en

    # General
    gen_ru = get_profile("general", language="russian")["report_instructions"]
    gen_en = get_profile("general", language="english")["report_instructions"]
    assert "Высокая плотность информации" in gen_ru
    assert "Сводная сравнительная матрица с верифицированными параметрами" in gen_ru
    assert "High information density" in gen_en
    assert "Summary comparative matrix with verified parameters" in gen_en


def test_p19_no_contradictory_universal_rules():
    """Verify that universal rules do not contain contradictory diagram directives (P19)."""
    for tone in VALID_TONES:
        rules_ru = build_universal_rules(language="russian", tone=tone)
        rules_en = build_universal_rules(language="english", tone=tone)

        # Must not contain contradictory phrases
        assert "архитектурным схемам" not in rules_ru
        assert "архитектурных диаграмм" not in rules_ru

        # Check clean wording in Rule 6
        if tone != "Explanatory":
            assert "техническому анализу и метрикам" in rules_ru
            assert "technical analysis, comparative matrices" in rules_en
        else:
            assert "механизмов работы компонента" in rules_ru
            assert "physical component mechanisms" in rules_en

        # Absence of evidence should not have system-specific Linux kernel socket buffers
        assert "net.ipv4.tcp_rmem" not in rules_ru
        assert "net.ipv4.tcp_rmem" not in rules_en


def test_p24_fail_fast_on_missing_profile(monkeypatch, tmp_path):
    """P24: Verify _load_raw_profiles fails fast with RuntimeError if a profile is missing or invalid."""
    from app.domain import profiles as prof_mod

    # Point directory to empty tmp_path
    monkeypatch.setattr(prof_mod, "_PROFILES_DIR", tmp_path)
    monkeypatch.setattr(prof_mod, "_RAW_PROFILES", {})

    with pytest.raises(RuntimeError) as exc_info:
        prof_mod._load_raw_profiles()
    assert "No profile YAML files found" in str(exc_info.value)
