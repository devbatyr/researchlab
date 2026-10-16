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
    assert "<sources>\nCTX\n</sources>" in text and "Information:" not in text  # PU-4.1


@pytest.mark.parametrize("source", ["web", "local"])
def test_report_prompt_requires_conclusion_then_references_and_forbids_invented_authors(report_prompt, source):
    text = report_prompt("Q", "CTX", source, tone=_tone("Analytical"))
    assert 'The report MUST end with a "## Conclusion" section.' in text
    assert "Do NOT invent authors" in text
    assert "You MUST write the report in the following language: english." in text


def test_report_prompt_target_length_is_a_target_not_a_minimum(report_prompt):
    text = report_prompt("Q", "CTX", "web", total_words=1500, tone=_tone("Analytical"))
    assert "Target ≈ 1500 words. Stop when the sources are exhausted; never pad the report to reach the target." in text


def test_report_prompt_objective_gets_no_opinion_demand_others_get_a_supported_conclusion(report_prompt):
    objective = report_prompt("Q", "CTX", "web", tone=_tone("Objective"))
    assert "State only what the sources say" in objective
    assert "concrete conclusion" not in objective
    for tone in ("Critical", "Explanatory", "Analytical"):
        other = report_prompt("Q", "CTX", "web", tone=_tone(tone))
        assert "Draw a concrete conclusion when the sources support it" in other
        assert "State only what the sources say" not in other


def test_report_prompt_uses_one_citation_scheme_n_and_no_reference_list(report_prompt):
    text = report_prompt("Q", "CTX", "web", tone=_tone("Analytical"))
    assert "Cite as [n] right after the fact, where n is the number in the source header; for several sources write [2][5]." in text
    assert 'Do not write a reference list or a "References" section; it is generated automatically.' in text
    assert "hyperlink" not in text and "plain full URL" not in text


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
    assert "Use only facts from the sources above and add no new numbers." in new


def test_pu31_conclusion_prompt_has_limitations_and_open_questions_instead_of_next_steps():
    parts = [_apply_args(pid)[1] for pid in
             ("patch_14c_conclusion_summary_line", "patch_14d_conclusion_points", "patch_14e_conclusion_heading")]
    new = "\n".join(parts)
    for gone in ("next steps", "implications", "Discuss any"):
        assert gone not in new
    assert "State the limitations and open questions: what the sources do not answer" in new
    assert "Use only facts from the report above; keep its [n] references and add no new numbers" in new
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


# ---- phase 4: numbered sources (MP-20) and message structure (PU-4.1 ... PU-4.4) ------------------------------------

@pytest.fixture(scope="module")
def numbering():
    ns: dict = {}
    helpers = _apply_args("patch_15a_numbered_sources_helpers")[1].split("    return instructions, True", 1)[1]
    assert _apply_args("patch_15a_numbered_sources_helpers")[0].endswith("    return instructions, True")  # anchor: the end of 14a
    exec(helpers, ns)
    return SimpleNamespace(**ns)


def _chunk(url, text="body"):
    return f"Source: {url}\nTitle: t {url}\nContent: {text}\n"


def test_mp20_sources_are_numbered_in_order_of_first_appearance_and_chunks_of_one_url_are_grouped(numbering):
    reg: dict = {}
    ctx = "\n\n".join([_chunk("http://a", "a1"), _chunk("http://b", "b1"), _chunk("http://a", "a2")])
    out = numbering._researchlab_number_sources(ctx, reg)
    assert reg == {"http://a": 1, "http://b": 2}
    assert out.count("[1] Source: http://a") == 1 and out.count("Source: http://a") == 1  # merged under one header
    assert out.index("[1] Source: http://a") < out.index("[2] Source: http://b")
    assert "a1" in out and "a2" in out and out.index("a2") < out.index("[2] Source")  # a2 moved next to a1


def test_mp20_same_url_gets_one_number_across_calls_of_a_run_detailed_flow(numbering):
    """intro, sub-report 1, sub-report 2, conclusion share one registry: numbering is run-wide."""
    reg = numbering._researchlab_registry(None)
    intro = numbering._researchlab_number_sources(_chunk("http://a") + "\n" + _chunk("http://b"), reg)
    sub1 = numbering._researchlab_number_sources([_chunk("http://b"), _chunk("http://c")], reg)  # a list context
    sub2 = numbering._researchlab_number_sources(_chunk("http://c") + _chunk("http://a") + _chunk("http://d"), reg)
    assert "[1] Source: http://a" in intro and "[2] Source: http://b" in intro
    assert "[2] Source: http://b" in sub1 and "[3] Source: http://c" in sub1
    assert "[3] Source: http://c" in sub2 and "[1] Source: http://a" in sub2 and "[4] Source: http://d" in sub2
    assert numbering._researchlab_source_map(reg) == {"1": "http://a", "2": "http://b", "3": "http://c", "4": "http://d"}


def test_mp20_registry_lives_on_the_run_handler_and_is_shared_by_all_calls_of_that_handler(numbering):
    class Handler:
        pass

    h1, h2 = Handler(), Handler()
    r1a = numbering._researchlab_registry(h1)
    r1a["http://x"] = 1
    assert numbering._researchlab_registry(h1) is r1a and numbering._researchlab_registry(h2) == {}
    assert numbering._researchlab_registry(None) is numbering._researchlab_registry(None)  # context-variable fallback


def test_mp20_context_without_source_headers_is_left_alone(numbering):
    reg: dict = {}
    assert numbering._researchlab_number_sources("just some text\nSource of truth: none", reg) == "just some text\nSource of truth: none"
    assert numbering._researchlab_number_sources("", reg) == "" and reg == {}
    assert numbering._researchlab_number_sources(None, reg) is None


def test_mp20_local_document_chunks_are_numbered_too(numbering):
    reg: dict = {}
    out = numbering._researchlab_number_sources("Source: my-docs/a.md\nContent:\ntext\n\nSource: my-docs/b.md\nSection: S >\nmore", reg)
    assert reg == {"my-docs/a.md": 1, "my-docs/b.md": 2} and "[2] Source: my-docs/b.md" in out


def test_mp20_patch_wiring_in_7a_7b_and_trace():
    seven_a = _literal("rg_new_7a")
    assert "_researchlab_number_sources(context, _src_registry)" in seven_a
    assert seven_a.count("_numbered_ctx") >= 3
    assert '"source_map": _researchlab_source_map(_src_registry)' in seven_a
    assert "Information" not in seven_a
    seven_b = _literal("rg_new_7b")
    assert "_researchlab_number_sources(context, _src_registry)" in seven_b
    old, new = _apply_args("patch_15b_intro_numbered_context")
    assert "research_summary=context," in old and "research_summary=_numbered_ctx," in new
    old, new = _apply_args("patch_15c_source_map_branch")
    assert "log_data['content']['source_map'] = data['source_map']" in new and "elif 'llm_calls' in data" in new


def test_pu43_44_checklist_and_example_only_for_the_full_research_report(numbering):
    text = numbering._researchlab_checklist("research_report")
    assert numbering._researchlab_checklist("subtopic_report") == ""
    assert numbering._researchlab_checklist("outline_report") == ""
    numbered = re.findall(r"(?m)^(\d)\. ", text)
    assert numbered == ["1", "2", "3"] and len(numbered) <= 6
    assert '"Not stated in the collected sources"' in text and "[n]" in text and '"## Conclusion"' in text
    rows = [ln for ln in text.splitlines() if ln.startswith("| ") and "---" not in ln and "Parameter" not in ln]
    assert len(rows) == 2 and "[3]" in rows[0] and "Not stated in the collected sources" in rows[1]
    assert not re.search(r"(?i)io_uring|epoll|raft|postgres|dpdk|stm32", text)  # the example is neutral
    assert "ends with" in text and "no reference list" in text


def test_pu43_checklist_is_the_last_thing_in_the_report_message():
    text = _literal("rg_new_7a")
    assert text.index("Reporting directives:") < text.index("_researchlab_checklist(report_type)")
    assert text.index("_researchlab_checklist(report_type)") < text.index("websocket.send_json")


def test_pu41_every_prompt_with_a_context_puts_it_into_a_sources_block():
    assert "<sources>\n{context}\n</sources>" in _apply_args("patch_15d_subtopic_sources_block")[1]
    assert "<sources>\n{research_summary}\n</sources>" in _apply_args("patch_15g_intro_sources_block")[1]
    assert "<sources>" in _apply_args("patch_15j_outline_sources_block")[1]
    assert "<sources>\n{context}\n</sources>" in _literal("prompts_new_12a")


def test_mp20_subtopic_intro_conclusion_cite_n_and_do_not_write_a_reference_list():
    sub = _apply_args("patch_15e_subtopic_citation_example")[1] + _apply_args("patch_15f_subtopic_citation_rule")[1]
    assert "[3]" in sub and "[2][5]" in sub and "Do not write a reference list" in sub and "hyperlink" not in sub
    assert "Cite as [n]" in _apply_args("patch_15h_intro_drop_hyperlinks")[1]
    assert "hyperlink" not in _apply_args("patch_15h_intro_drop_hyperlinks")[1]
    concl = _apply_args("patch_15i_conclusion_citations")[1]
    assert "[n]" in concl and "do not write a reference list" in concl and "hyperlink" not in concl
    assert "cite sources as [n]" in _apply_args("patch_14f_outline_conclusion")[1]


def test_pu42_skeleton_is_a_recommendation_without_a_references_section(report_prompt):
    text = report_prompt("Q", "CTX", "web", tone=_tone("Analytical"))
    assert 'Suggested structure (the headings are a default; adapt them to the topic): "## Summary"' in text
    assert '"## Gaps in the sources"' in text and text.index('"## Summary"') < text.index('"## Conclusion"')
    assert '"## References"' not in text.replace('a "References" section', "")
