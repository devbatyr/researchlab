"""Phase 1 (PU-1.5, MP-32): the upstream prompt overrides and the length formula of scripts/patch_server_utils.py.

The patched texts live in the patch script as string literals. They are extracted with ast and executed against small
stubs, so the final wording and the formula are tested without the core image (the dumps cover the image itself).
scripts/ is mounted at /scripts by `make test`; on a host checkout it is found next to telegram_bot/.
"""

import ast
import re
from datetime import date
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
_TREE = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))


def _literal(name: str) -> str:
    for node in _TREE.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in scripts/patch_server_utils.py")


def _apply_args(patch_id: str) -> list[str]:
    """Positional string arguments of the apply(...) call for this patch id (path variable and flags dropped)."""
    for node in ast.walk(_TREE):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "apply" and len(node.args) >= 4:
            if ast.literal_eval(node.args[1]) == patch_id:
                return [ast.literal_eval(a) if isinstance(a, ast.Constant) else _literal(a.id) for a in node.args[2:4]]
    raise AssertionError(f"apply() for {patch_id} not found")


class _ReportSource(Enum):
    Web = "web"
    Local = "local"


def _tone(name: str):
    return SimpleNamespace(name=name, value=f"{name} (stub description)")


@pytest.fixture(scope="module")
def report_prompt():
    body = _literal("prompts_new_12a")
    ns = {"ReportSource": _ReportSource, "date": date}
    exec(
        "def generate_report_prompt(question, context, report_source, report_format='apa', total_words=1000, "
        "tone=None, language='english'):\n" + body,
        ns,
    )
    return ns["generate_report_prompt"]


FORBIDDEN = (
    r"own opinion", r"as long as you can", r"\bAPA\b", r"career", r"(?i:at least [^.\n]*words)", r"(?i:minimum (length )?of)",
    r"Author, A\. A\.", r"without hyperlinks",
)


@pytest.mark.parametrize("source", ["web", "local"])
@pytest.mark.parametrize("tone", ["Objective", "Critical", "Analytical", None])
def test_report_prompt_has_no_removed_phrases(report_prompt, source, tone):
    text = report_prompt("Q", "CTX", source, total_words=1200, tone=_tone(tone) if tone else None)
    for pat in FORBIDDEN:
        assert not re.search(pat, text), pat
    assert "Information: \"CTX\"" in text


@pytest.mark.parametrize("source", ["web", "local"])
def test_report_prompt_requires_conclusion_then_references_and_forbids_invented_authors(report_prompt, source):
    text = report_prompt("Q", "CTX", source, tone=_tone("Analytical"))
    assert 'The report MUST end with a "## Conclusion" section, followed by the "## References" section.' in text
    assert "Do NOT invent authors" in text
    assert "You MUST write the report in the following language: english." in text


def test_report_prompt_target_length_is_a_target_not_a_minimum(report_prompt):
    text = report_prompt("Q", "CTX", "web", total_words=1500, tone=_tone("Analytical"))
    assert "Target ≈ 1500 words. Stop when the sources are exhausted; never pad the report to reach the target." in text


def test_report_prompt_objective_gets_no_opinion_demand_others_get_a_supported_conclusion(report_prompt):
    objective = report_prompt("Q", "CTX", "web", tone=_tone("Objective"))
    assert "State only what the information says" in objective
    assert "concrete conclusion" not in objective
    for tone in ("Critical", "Explanatory", "Analytical"):
        other = report_prompt("Q", "CTX", "web", tone=_tone(tone))
        assert "Draw a concrete conclusion when the information supports it" in other
        assert "State only what the information says" not in other


def test_report_prompt_uses_one_citation_scheme_with_plain_url_references(report_prompt):
    text = report_prompt("Q", "CTX", "web", tone=_tone("Analytical"))
    assert text.count("markdown hyperlinks") == 1
    assert "as a plain full URL" in text
    assert "hyperlinked" not in text


@pytest.mark.parametrize("patch_id,must_go,must_stay", [
    ("patch_12b_subtopic_prompt_format", "APA|format", "markdown"),
    ("patch_12c_subtopic_prompt_length", "minimum length", "Target ≈ {total_words} words"),
    ("patch_12d_outline_prompt_length", "a minimum of", "target of about {total_words} words"),
])
def test_subtopic_and_outline_prompts_lose_apa_and_minimum_length(patch_id, must_go, must_stay):
    old, new = _apply_args(patch_id)
    assert any(part.lower() in old.lower() for part in must_go.split("|"))
    assert not re.search(r"(?i)\bAPA\b|minimum", new)
    assert must_stay.lower() in new.lower()


# ---- MP-32 ---------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def total_words():
    ns: dict = {}
    code = _apply_args("patch_12e_total_words_helper")[1].split("\n\n\n", 1)[1]  # drop the logger line, keep the helper
    exec(code, ns)
    return ns["_researchlab_total_words"]


@pytest.mark.parametrize("chars,expected", [
    (0, 700), (1, 700), (10_000, 700), (10_500, 700), (10_501, 700), (11_000, 733),
    (15_000, 1000), (30_000, 2000), (37_499, 2499), (37_500, 2500), (49_152, 2500), (500_000, 2500),
])
def test_total_words_is_clamped_context_chars_over_15(total_words, chars, expected):
    assert total_words(chars) == expected


def test_total_words_is_monotonic_and_stays_within_bounds(total_words):
    values = [total_words(n) for n in range(0, 60_000, 500)]
    assert values == sorted(values)
    assert min(values) == 700 and max(values) == 2500
    assert total_words(10_000) < total_words(40_000)  # a thin context asks for a shorter report than a full one


def test_patch_7a_wires_the_formula_to_both_prompt_calls_and_drops_the_conclusions_clause():
    text = _literal("rg_new_7a")
    assert "_total_words = _researchlab_total_words(_ctx_chars)" in text
    assert text.index("context = context[:_max_ctx_chars]") < text.index("_ctx_chars = len(context)")  # after the budget
    assert text.count("total_words=_total_words") == 2
    assert "cfg.total_words" not in text
    assert "or conclusions beyond what the gathered sources state" not in text  # PU-1.4: single wording lives in rule 3
    assert "Not stated in the collected sources" in text


# ---- phase 3: stage coverage (PU-3.1 ... PU-3.3) --------------------------------------------------------------------

UNIVERSAL = (
    "Reporting rules:\n1. Scope: describe isolated components only.\n2. Language: write everything in English.\n"
    "3. Conclusions: draw a direct conclusion.\n4. Missing data: write \"Not stated in the collected sources\".\n"
    "5. Style: skip textbook definitions.\n6. Math: write equations in LaTeX."
)
FULL = "Report Requirements:\n- Tables: compare components.\n\n- Selected Tone Directive (Analytical):\nCompare.\n\n" + UNIVERSAL


@pytest.fixture(scope="module")
def directives():
    ns: dict = {}
    code = _apply_args("patch_14a_directives_by_report_type")[1].split("\n\n\n", 1)[1]
    exec(code, ns)
    return ns["_researchlab_directives"]


def test_pu32_research_report_gets_the_full_set_and_the_grounding_block(directives):
    assert directives(FULL, "research_report") == (FULL, True)
    assert directives(FULL, "resource_report") == (FULL, True)  # other types keep the old behavior


def test_pu32_subtopic_report_gets_only_the_universal_rules_without_tables(directives):
    text, grounding = directives(FULL, "subtopic_report")
    assert text == UNIVERSAL and grounding is False
    assert "Tables" not in text and "Tone Directive" not in text and "Report Requirements" not in text


def test_pu32_outline_report_gets_only_scope_and_missing_data(directives):
    text, grounding = directives(FULL, "outline_report")
    assert grounding is False
    assert text.splitlines() == [
        "Reporting rules:", "1. Scope: describe isolated components only.",
        "4. Missing data: write \"Not stated in the collected sources\".",
    ]


@pytest.mark.parametrize("report_type", ["research_report", "subtopic_report", "outline_report"])
def test_pu32_without_profile_instructions_or_marker_the_old_behavior_is_kept(directives, report_type):
    assert directives(None, report_type) == (None, True)
    assert directives("", report_type) == ("", True)
    assert directives("some other text", report_type) == ("some other text", True)


def test_pu32_patch_7a_uses_the_helper_and_skips_the_grounding_block_when_told():
    text = _literal("rg_new_7a")
    assert "_researchlab_directives(instructions, report_type)" in text
    assert "if not _grounding_block:" in text
    assert text.count("Grounding rules:") == 1  # no second copy of the texts


def test_pu31_introduction_gets_a_grounding_line():
    old, new = _apply_args("patch_14b_intro_grounding")
    assert new.startswith(old)
    assert "Use only facts from the information above; keep the links to its sources and add no new numbers." in new


def test_pu31_conclusion_prompt_has_limitations_and_open_questions_instead_of_next_steps():
    parts = [_apply_args(pid)[1] for pid in
             ("patch_14c_conclusion_summary_line", "patch_14d_conclusion_points", "patch_14e_conclusion_heading")]
    new = "\n".join(parts)
    for gone in ("next steps", "implications", "Discuss any"):
        assert gone not in new
    assert "State the limitations and open questions: what the sources do not answer" in new
    assert "Use only facts from the report above; keep its links to sources and add no new numbers" in new
    assert 'Start the conclusion with the heading "## Conclusion".' in new


def test_pu31_outline_prompt_ends_with_a_conclusion_section():
    old, new = _apply_args("patch_14f_outline_conclusion")
    assert new.startswith(old) and '## Conclusion' in new


def test_pu33_subquery_prompt_has_format_example_and_no_objective_opinion():
    old, new = _apply_args("patch_14g_subquery_format")
    assert "objective opinion" in old and "objective opinion" not in new and "google" not in new
    assert "{max_iterations} search queries" in new  # the number of queries is unchanged
    assert "3-8 words of plain keywords, no quotes or operators, one aspect per query" in new
    assert new.count("Example for the task") == 1
    assert not re.search(r"(?i)io_uring|epoll|raft|postgres|dpdk|stm32", new)  # the example is neutral
