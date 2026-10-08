import pytest
from app.domain.profiles import (
    DEFAULT_PROFILE_ID,
    PROFILE_ORDER,
    RESEARCH_PROFILES,
    VALID_TONES,
    get_all_profiles,
    get_profile,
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
        if language == "russian":
            assert "EXPLANATION PERMITTED" in report_inst
        else:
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
        # All 4 tones must produce distinct search guidance and report instructions
        assert len(guidances) == len(TONES), f"Profile {pid} has duplicated subquery guidance across tones"
        assert len(instructions) == len(TONES), f"Profile {pid} has duplicated report instructions across tones"
