"""Phase 2 (PU-2.1 ... PU-2.5): shorter profile texts, no profile examples in search directives, size budgets.

Texts of the bot side are checked on the assembled profiles (all 5 profiles x 4 tones); the core-side texts of
scripts/patch_server_utils.py (patch 8, closed-domain block of 7a) are extracted with ast.
"""

import ast
import re
from pathlib import Path

import pytest

from app.domain.profiles import PROFILE_ORDER, VALID_TONES, build_universal_rules, get_profile

ROOT = Path(__file__).resolve().parents[2]
COMBOS = [(p, t) for p in PROFILE_ORDER for t in VALID_TONES]
CAPS = re.compile(r"\b(CATEGORICALLY|STRICTLY|MANDATORY|CRITICAL|FORBIDDEN|EXCLUSIVELY|ONLY|NEVER|MUST|DO NOT|NOT)\b")
PROFILE_EXAMPLES = re.compile(
    r"(?i)io_uring|epoll|jemalloc|mimalloc|syscall|sysctl|ulimit|seccomp|cgroups|timing diagram|llama\.cpp|vllm|"
    r"flashattention|gguf|klipper|corexy|cc1101|esp32|radiolib|reddit|tokio|kafka|struct io_uring"
)


def _patch_literal(name: str) -> str:
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found")


@pytest.mark.parametrize("tone", VALID_TONES)
def test_pu21_universal_rules_fit_1200_chars_in_seven_numbered_rules(tone):
    rules = build_universal_rules(tone=tone)
    assert len(rules) <= 1200
    assert re.findall(r"(?m)^(\d)\. ", rules) == list("1234567")
    assert rules.endswith(
        "7. Prefer the newest version of a document; name the version when a fact depends on it. "
        "Mailing-list/RFC proposals are not merged APIs \u2014 say so if you cite them."
    )  # MP-11, verbatim
    assert not CAPS.search(rules.replace("LaTeX", "")), CAPS.search(rules)


@pytest.mark.parametrize("pid,tone", COMBOS)
def test_pu25_report_instructions_fit_the_budget_of_2500_chars(pid, tone):
    assert len(get_profile(pid, tone=tone)["report_instructions"]) <= 2500


@pytest.mark.parametrize("pid,tone", COMBOS)
def test_pu21_topology_ban_is_stated_once_and_without_the_example(pid, tone):
    p = get_profile(pid, tone=tone)
    assert len(re.findall(r"(?i)topolog", p["report_instructions"])) == 1
    assert "Node A" not in p["report_instructions"] and "C4" not in p["report_instructions"]
    assert not re.search(r"(?i)topolog", p["role_prompt"] + p["subquery_guidance"])
    assert len(re.findall(r"(?i)caps|CATEGORICALLY|EXCLUSIVELY", p["report_instructions"])) == 0


@pytest.mark.parametrize("pid", PROFILE_ORDER)
def test_pu22_role_prompt_is_two_or_three_sentences_without_filler(pid):
    role = get_profile(pid)["role_prompt"].strip()
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", role) if x]
    assert 2 <= len(sentences) <= 3, sentences
    assert len(role) <= 450
    for filler in ("2026", "exhaustive", "mathematically", "uncompromising", "downstream"):
        assert filler not in role.lower()


@pytest.mark.parametrize("pid,tone", COMBOS)
def test_pu23_search_directives_have_no_profile_examples(pid, tone):
    p = get_profile(pid, tone=tone)
    assert not PROFILE_EXAMPLES.search(p["subquery_guidance"]), PROFILE_EXAMPLES.search(p["subquery_guidance"])
    assert not PROFILE_EXAMPLES.search(p["role_prompt"])


@pytest.mark.parametrize("pid,tone", COMBOS)
def test_pu24_no_mandatory_matrix_and_no_second_absence_phrase(pid, tone):
    inst = get_profile(pid, tone=tone)["report_instructions"]
    for bad in ("Mandatory", "MANDATORY", "comparative matrix", "synthesize metrics", "N/A", "Not Applicable"):
        assert bad not in inst, bad
    assert inst.count("Not stated in the collected sources") >= 1


@pytest.mark.parametrize("tone", VALID_TONES)
def test_pu24_systems_table_only_with_values_from_the_sources(tone):
    inst = get_profile("systems", tone=tone)["report_instructions"]
    assert "for a single component give a parameter table" in inst
    assert "Include only values stated in the sources and add no rows or columns without data" in inst


@pytest.mark.parametrize("pid,tone", COMBOS)
def test_pu24_specification_parity_only_in_systems_and_hardware(pid, tone):
    has = "specification compliance" in get_profile(pid, tone=tone)["report_instructions"]
    assert has == (pid in ("systems", "hardware"))


@pytest.mark.parametrize("pid,tone", COMBOS)
def test_pr11_documented_risks_rule_is_stated_once(pid, tone):
    inst = get_profile(pid, tone=tone)["report_instructions"]
    assert len(re.findall(r"(?i)only if (the )?(sources|explicitly|they)[^.]*document", inst)) == 1


def test_core_texts_closed_domain_block_is_short_without_caps_and_without_duplicates():
    text = _patch_literal("rg_new_7a")
    assert "Grounding rules:" in text and "Reporting directives:" in text
    assert "CRITICAL ENGINEERING" not in text and "MANDATORY" not in text
    assert "Translate all source quotes" not in text  # language is in the profile rules
    assert "memory leaks" not in text  # the risks rule lives in the profile rules only


def test_core_patch_8_boundary_is_one_line_without_example_or_handoff():
    text = _patch_literal("prompts_new")
    assert "Architecture Agent" not in text and "Edge layers" not in text and "CRITICAL" not in text
    assert text.count("isolated component") == 1


@pytest.mark.parametrize("pid,tone", COMBOS)
def test_pu33_search_directives_of_a_profile_fit_400_chars(pid, tone):
    assert len(get_profile(pid, tone=tone)["subquery_guidance"]) <= 400


@pytest.mark.parametrize("tone", VALID_TONES)
def test_r21_systems_parameter_table_includes_configuration_defaults(tone):
    inst = get_profile("systems", tone=tone)["report_instructions"]
    assert "the configuration parameters and their defaults that the sources state" in inst
    assert inst.count("defaults") == 1  # one phrase, no new mandatory block
