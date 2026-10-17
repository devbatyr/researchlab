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

    # Verify tone-specific universal rule behavior (PU-1.4, PU-2.1)
    if tone == "Objective":
        assert "No evaluative judgments" in report_inst
        assert "draw a direct conclusion" not in report_inst
    else:
        assert "draw a direct conclusion when the sources support it" in report_inst
        assert "No evaluative judgments" not in report_inst[report_inst.index("Reporting rules:"):]

    if tone == "Explanatory":
        assert "step by step" in report_inst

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
    """Each profile keeps its own requirements (PU-2.4 wording: tables only with values from the sources)."""
    sys_inst = get_profile("systems")["report_instructions"]
    assert "primary sources" in sys_inst
    assert "latency P99" in sys_inst and "throughput ceiling" in sys_inst
    assert "FFI vs core attribution" in sys_inst
    assert "net.ipv4.tcp_rmem" not in sys_inst  # PU-1.1: the OS-level decomposition block is gone

    hw_inst = get_profile("hardware")["report_instructions"]
    assert "register tables" in hw_inst
    assert "datasheets" in hw_inst

    ai_inst = get_profile("local_ai")["report_instructions"]
    assert "KV cache VRAM" in ai_inst
    assert "RTX 4090, Apple Silicon" in ai_inst
    assert "ArXiv" in ai_inst

    dd_inst = get_profile("due_diligence")["report_instructions"]
    assert "No sponsored or affiliate marketing reviews" in dd_inst
    assert "table of critical component vulnerabilities" in dd_inst

    gen_inst = get_profile("general")["report_instructions"]
    assert "High information density" in gen_inst
    assert "Compare in a table" in gen_inst


def test_p19_no_contradictory_universal_rules():
    """Universal rules carry no diagram directives and no system-specific examples (P19)."""
    for tone in VALID_TONES:
        rules_en = build_universal_rules(language="english", tone=tone)
        assert "архитектурным схемам" not in rules_en
        assert "архитектурных диаграмм" not in rules_en
        if tone != "Explanatory":
            assert "go straight to the analysis and the verified metrics" in rules_en
        else:
            assert "explain mechanisms, execution logic, and formulas step by step" in rules_en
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
    assert "No evaluative judgments" in objective
    for tone in ("Critical", "Explanatory", "Analytical"):
        inst = get_profile(profile_id, tone=tone)["report_instructions"]
        assert "uncompromising conclusion" not in inst.lower()
        assert "draw a direct conclusion when the sources support it" in inst


def test_pr01_rule_4_allows_mechanisms_but_pins_every_number_to_sources():
    rules = build_universal_rules(tone="Analytical")
    rule4 = rules[rules.index("4. Missing data"):rules.index("5. Style")]
    assert CANONICAL_ABSENCE in rule4
    assert "explain a mechanism" in rule4
    assert "every number, limit, register, flag, or function name must come from the sources" in rule4
    assert "decomposition" not in rule4.lower()


def test_pr06_hardware_failure_modes_are_not_typical_and_documented_only_via_the_single_rule():
    for tone in TONES:
        inst = get_profile("hardware", tone=tone)["report_instructions"]
        assert "typical" not in inst.lower()
        assert "Describe risks and failures only if the sources document them." in inst  # PR-11: stated once


# ---- wave 2, PW-0.1: domain tiers and the deny list -------------------------------------------------------------------

from app.domain.profiles import get_profile as _get_profile, load_deny_domains  # noqa: E402
from app.domain.source_meta import host_matches  # noqa: E402

SYSTEMS = _get_profile("systems")
HARDWARE = _get_profile("hardware")
LOCAL_AI = _get_profile("local_ai")
DD = _get_profile("due_diligence")
GENERAL = _get_profile("general")



def test_profiles_carry_tiers_as_in_mp12():
    assert HARDWARE["primary_domains"] == ["st.com", "espressif.com", "ti.com", "nxp.com", "infineon.com", "microchip.com", "nordicsemi.com"]
    assert {"github.com", "readthedocs.io"} <= set(HARDWARE["secondary_domains"])
    assert {"kernel.org", "man7.org", "doc.dpdk.org", "postgresql.org", "raft.github.io", "docs.rs"} <= set(SYSTEMS["primary_domains"])
    assert {"lwn.net", "github.com"} <= set(SYSTEMS["secondary_domains"])
    assert LOCAL_AI["primary_domains"] == ["arxiv.org", "huggingface.co"]
    assert LOCAL_AI["secondary_domains"] == ["github.com"]
    assert DD["primary_domains"] == [] and GENERAL["primary_domains"] == [] and GENERAL["secondary_domains"] == []


def test_deny_list_is_shared_and_loaded_from_its_own_file():
    deny = load_deny_domains()
    assert {"otvertka.kz", "chipdip.ru", "youtube.com", "pinterest.*", "facebook.com", "medium.com", "aws.plainenglish.io"} <= set(deny)
    for p in (SYSTEMS, HARDWARE, LOCAL_AI, DD, GENERAL):
        assert p["deny_domains"] == deny
    from app.domain.profiles import PROFILE_ORDER, get_all_profiles

    assert [p["id"] for p in get_all_profiles()] == list(PROFILE_ORDER)  # deny_domains.yaml is not a profile


@pytest.mark.parametrize("host,pattern,expected", [
    ("docs.kernel.org", "kernel.org", True),
    ("kernel.org", "kernel.org", True),
    ("lore.kernel.org", "docs.kernel.org", False),
    ("notkernel.org", "kernel.org", False),
    ("foo.readthedocs.io", "readthedocs.io", True),
    ("pinterest.com", "pinterest.*", True),
    ("pinterest.co.uk", "pinterest.*", True),
    ("de.pinterest.com", "pinterest.*", False),
    ("www.pinterest.com", "pinterest.*", True),
    ("amazon.de", "amazon.*", True),
    ("amazon.co.uk", "amazon.*", True),
    ("aws.amazon.com", "amazon.*", False),
    ("docs.aws.amazon.com", "amazon.*", False),
    ("pinterest.example.org.evil", "pinterest.*", False),
    ("mypinterest.com", "pinterest.*", False),
    ("", "kernel.org", False),
])
def test_host_matching_covers_subdomains_and_wildcard_suffix(host, pattern, expected):
    assert host_matches(host, pattern) is expected




def test_wildcard_deny_hits_the_shop_but_not_subdomain_documentation():
    from app.domain.source_meta import tier

    for url in ("https://www.amazon.de/dp/B0", "https://amazon.com/x", "https://www.pinterest.co.uk/pin/1"):
        assert tier(url, SYSTEMS) == "deny"
    for url in ("https://docs.aws.amazon.com/AmazonS3/latest/userguide/", "https://aws.amazon.com/blogs/x/"):
        assert tier(url, SYSTEMS) != "deny"


def test_only_the_dpdk_netlify_mirror_is_denied():
    from app.domain.source_meta import tier

    assert tier("https://dreamy-noether-22777e.netlify.app/guides/x.html", SYSTEMS) == "deny"
    assert tier("https://some-project.netlify.app/docs/", SYSTEMS) != "deny"
    assert "netlify.app" not in load_deny_domains()
