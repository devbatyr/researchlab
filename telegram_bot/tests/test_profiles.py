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
LANGUAGES = ("english",)

CANONICAL_ABSENCE = "Not stated in the collected sources"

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
    assert p["language"] == "english"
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
        assert "OBJECTIVE SPECIFICATION" in report_inst
        assert "NO FALSE BALANCE" not in report_inst
    else:
        assert "NO FALSE BALANCE" in report_inst

    if tone == "Explanatory":
        assert "EXPLANATION PERMITTED" in report_inst

    # Specific constraints verification (English, E2)
    if profile_id == "hardware" and tone == "Objective":
        assert "datasheet" in report_inst.lower()
        assert CANONICAL_ABSENCE in report_inst

    if profile_id == "local_ai" and tone == "Analytical":
        assert "table" in report_inst.lower()
        assert "charts" in report_inst.lower() or "graph" in report_inst.lower()

    if profile_id == "due_diligence" and tone == "Analytical":
        assert "date" in report_inst.lower()
        assert "range" in report_inst.lower()


def test_distinct_tone_directives_per_profile():
    for pid in PROFILES:
        guidances = set()
        instructions = set()
        for tone in TONES:
            p = get_profile(pid, language="english", tone=tone)
            guidances.add(p["subquery_guidance"])
            instructions.add(p["report_instructions"])
        assert len(guidances) == len(TONES), f"Profile {pid} has duplicated subquery guidance across tones"
        assert len(instructions) == len(TONES), f"Profile {pid} has duplicated report instructions across tones"


def test_p18_profile_specific_report_requirements():
    """Verify each profile includes its specific requirements (E2/P18 in English)."""
    # Systems
    sys_inst = get_profile("systems")["report_instructions"]
    assert "primary sources" in sys_inst
    assert "Latency P99" in sys_inst
    assert "Throughput Ceiling" in sys_inst
    assert "FFI vs Core Attribution" in sys_inst
    assert "net.ipv4.tcp_rmem" not in sys_inst  # PU-1.1: the OS-level decomposition block is gone

    # Hardware
    hw_inst = get_profile("hardware")["report_instructions"]
    assert "register configuration tables" in hw_inst
    assert "datasheets (TI, Espressif, NXP)" in hw_inst

    # Local AI
    ai_inst = get_profile("local_ai")["report_instructions"]
    assert "KV cache VRAM" in ai_inst
    assert "RTX 4090, Apple Silicon" in ai_inst
    assert "ArXiv" in ai_inst

    # Due Diligence
    dd_inst = get_profile("due_diligence")["report_instructions"]
    assert "STRICT BAN on sponsored and affiliate marketing reviews" in dd_inst
    assert "Summary matrix of critical component vulnerabilities" in dd_inst

    # General
    gen_inst = get_profile("general")["report_instructions"]
    assert "High information density" in gen_inst
    assert "Summary comparative matrix with verified parameters" in gen_inst


def test_p19_no_contradictory_universal_rules():
    """Verify that universal rules do not contain contradictory diagram directives (P19)."""
    for tone in VALID_TONES:
        rules_en = build_universal_rules(language="english", tone=tone)

        # Must not contain contradictory phrases
        assert "архитектурным схемам" not in rules_en
        assert "архитектурных диаграмм" not in rules_en

        # Check clean wording in Rule 6
        if tone != "Explanatory":
            assert "technical analysis, comparative matrices" in rules_en
        else:
            assert "physical component mechanisms" in rules_en

        # Absence of evidence should not have system-specific Linux kernel socket buffers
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


# ---- phase 1 (PU-1.1 ... PU-1.4): contradictions removed from the assembled instructions -------------------------------

ABSENCE_VARIANTS = re.compile(
    r"(?i)(data is not provided|not provided in (the )?verified|not found in (the )?verified|value not found|"
    r"no data (is )?(available|provided)|not (available|specified) in (the )?(verified|collected))"
)
REMOVED_PHRASES = (
    "Decomposition at OS & runtime level",
    "typical hardware failure modes",
    "own opinion",
    "as long as you can",
    "first-principles decomposition",
    "derived from first principles",
)


@pytest.mark.parametrize("profile_id", PROFILES)
@pytest.mark.parametrize("tone", TONES)
def test_pr05_one_canonical_absence_phrase_and_no_variants(profile_id, tone):
    p = get_profile(profile_id, tone=tone)
    text = "\n".join([p["report_instructions"], p["subquery_guidance"], p["role_prompt"]])
    assert CANONICAL_ABSENCE in p["report_instructions"]
    assert not ABSENCE_VARIANTS.findall(text), ABSENCE_VARIANTS.findall(text)
    # the canonical phrase appears verbatim, never reworded in lower case or with other quotes around different words
    for m in re.finditer(r"(?i)not stated in the collected sources?", text):
        assert m.group(0) == CANONICAL_ABSENCE


@pytest.mark.parametrize("profile_id", PROFILES)
@pytest.mark.parametrize("tone", TONES)
def test_removed_contradictory_phrases_are_gone(profile_id, tone):
    p = get_profile(profile_id, tone=tone)
    text = "\n".join([p["report_instructions"], p["subquery_guidance"], p["role_prompt"]])
    for phrase in REMOVED_PHRASES:
        assert phrase.lower() not in text.lower(), phrase
    assert not re.search(r"(?i)\bat least [^.\n]*words", text)
    assert not re.search(r"\bAPA\b", text)


@pytest.mark.parametrize("profile_id", PROFILES)
def test_pr03_objective_has_no_uncompromising_conclusion_and_no_evaluation_demand(profile_id):
    objective = get_profile(profile_id, tone="Objective")["report_instructions"]
    assert "uncompromising conclusion" not in objective.lower()
    assert "OBJECTIVE SPECIFICATION" in objective
    assert "No evaluative judgments" in objective
    for tone in ("Critical", "Explanatory", "Analytical"):
        inst = get_profile(profile_id, tone=tone)["report_instructions"]
        assert "uncompromising conclusion" not in inst.lower()
        assert "Draw a direct conclusion when the sources support it" in inst


def test_pr01_rule_4_allows_mechanisms_but_pins_every_number_to_sources():
    rules = build_universal_rules(tone="Analytical")
    rule4 = rules[rules.index("4. EXPLICIT ABSENCE"):rules.index("5. SPECIFICATION PARITY")]
    assert CANONICAL_ABSENCE in rule4
    assert "explain a mechanism" in rule4
    assert "every number, limit, register, flag, or function name must come from the sources" in rule4
    assert "decomposition" not in rule4.lower()


def test_pr06_hardware_failure_modes_are_tied_to_sources():
    for tone in TONES:
        inst = get_profile("hardware", tone=tone)["report_instructions"]
        assert "that are documented in the sources" in inst
