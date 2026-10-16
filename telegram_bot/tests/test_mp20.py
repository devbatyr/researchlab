"""MP-20, bot side: recognition of [n], removal of the model's sources section, `## References` from the source map."""

import json

import pytest

from app.config import Settings
from app.domain.grounding import (
    analyze_citations,
    append_references,
    build_references,
    count_sources_sections,
    ensure_sources_section,
    extract_citations,
    parse_source_map,
    remove_sources_sections,
    verify_grounding,
)
from app.domain.models import ResearchRequest
from app.services.runner import ResearchRunner

MAP = {1: "https://a.example/x", 2: "https://b.example/y", 3: "https://c.example/z"}
BODY = "# Title\n\nThe ring has 16 slots [1]. Producers use CAS [1][3].\n\n## Conclusion\n\nDone [3].\n"


# ---- recognition ----------------------------------------------------------------------------------------------------


def test_citations_n_and_adjacent_and_comma_forms_are_recognised_in_order():
    assert extract_citations("a [1] b [2][5] c [3, 4] d [1]") == [1, 2, 5, 3, 4, 1]
    assert extract_citations("no citations here") == []


@pytest.mark.parametrize("text", [
    "array a[1] and b[2][3]",
    "see [1](https://x.example) and [2](url)",
    "`code [1]` and ```\nint x[1];\n[4]\n```",
    "plain [abc] and [] and [1234]",
    "price [ 1 ]",
])
def test_things_that_are_not_citations_are_ignored(text):
    assert extract_citations(text) == []


def test_analyze_splits_cited_and_invalid_numbers():
    assert analyze_citations("x [1] y [3][9] z [2]", MAP) == {"cited": [1, 2, 3], "invalid": [9]}
    assert analyze_citations("nothing", MAP) == {"cited": [], "invalid": []}


def test_the_validator_sees_the_same_facts_with_and_without_citations():
    ctx = ["Source: http://a\nTitle: t\nContent: SPI_CR1 SPE bit 6, clock 18 MHz, 0x4001300"]
    plain = "The SPE bit enables the SPI at 18 MHz, base 0x4001300, and 9 MHz."
    cited = "The SPE bit enables the SPI at 18 MHz [1], base 0x4001300 [1][2], and 9 MHz [2, 3]."
    a, b = verify_grounding(plain, ctx), verify_grounding(cited, ctx)
    assert a.ungrounded_facts == b.ungrounded_facts and a.grounding_rate == b.grounding_rate


# ---- removal of the model's sources section --------------------------------------------------------------------------


@pytest.mark.parametrize("title", ["References", "Sources", "Bibliography", "Reference List", "Источники", "Список литературы",
                                   "Sources (collected automatically)", "Sources and References", "Source Documents"])
@pytest.mark.parametrize("level", ["#", "##", "###", "####"])
def test_any_title_at_any_level_is_removed_up_to_the_end(title, level):
    text = BODY + f"\n{level} {title}\n\n- https://x.example/1\n- https://x.example/2\n"
    cleaned, n = remove_sources_sections(text)
    assert n == 1 and cleaned == BODY.rstrip("\n") + "\n" and "x.example" not in cleaned


def test_the_section_stops_at_the_next_heading_of_the_same_or_a_higher_level():
    text = "# T\n\ntext\n\n## References\n\n- https://x\n### Notes inside\nmore refs\n\n## Appendix\n\nkept text\n"
    cleaned, n = remove_sources_sections(text)
    assert n == 1 and "kept text" in cleaned and "Appendix" in cleaned and "https://x" not in cleaned and "Notes inside" not in cleaned

    text = "## Part\n\ntext\n\n### Sources\n\n- https://x\n\n## Next\n\nafter\n"
    cleaned, n = remove_sources_sections(text)
    assert n == 1 and "## Next" in cleaned and "after" in cleaned and "https://x" not in cleaned


def test_bold_title_two_sections_and_the_rule_before_a_section_go_away_together():
    text = "# T\n\nbody\n\n---\n\n**References**\n\n- https://x\n\n## Conclusion\n\nend\n\n## Sources\n\n- https://y\n"
    cleaned, n = remove_sources_sections(text)
    assert n == 2 and "---" not in cleaned and "https://" not in cleaned and cleaned.rstrip().endswith("end")
    assert count_sources_sections(cleaned) == 0


def test_a_heading_inside_a_code_fence_is_not_a_section():
    text = "# T\n\n```md\n## References\n- https://example\n```\n\nafter\n"
    cleaned, n = remove_sources_sections(text)
    assert n == 0 and cleaned == text and count_sources_sections(text) == 0


def test_other_headings_with_similar_words_stay():
    text = "# T\n\n## Sources of latency\n\ntext\n\n## References to the spec\n\nmore\n"
    cleaned, n = remove_sources_sections(text)
    assert n == 0 and cleaned == text


def test_text_without_a_sources_section_is_unchanged_except_the_final_newline():
    assert remove_sources_sections("# T\n\nbody") == ("# T\n\nbody\n", 0)
    assert remove_sources_sections("") == ("", 0)


# ---- References from the map ----------------------------------------------------------------------------------------


def test_references_list_cited_sources_by_number_then_other_collected_sources():
    refs = build_references(MAP, [3, 1])
    assert refs == (
        "## References\n\n- [1] https://a.example/x\n- [3] https://c.example/z\n\n"
        "### Other collected sources\n\n- [2] https://b.example/y\n"
    )
    assert build_references(MAP, []).startswith("## References\n\n### Other collected sources\n\n- [1]")
    assert build_references(MAP, [1, 2, 3]) == "## References\n\n- [1] https://a.example/x\n- [2] https://b.example/y\n- [3] https://c.example/z\n"
    assert build_references({}, [1]) == ""


def test_append_references_uses_the_citations_of_the_report_and_ignores_invalid_ones():
    out = append_references(BODY + "Wrong [9].\n", MAP)
    assert out.count("## References") == 1 and "- [1] https://a.example/x" in out and "- [9]" not in out
    assert out.index("- [3]") < out.index("### Other collected sources") < out.index("- [2]")


def test_ensure_sources_section_with_a_map_replaces_whatever_the_model_wrote():
    model = BODY + "\n## References\n\nSmith, A. (2023). Made up. https://nowhere.example\n"
    out = ensure_sources_section(model, ["ignored"], source_map=MAP)
    assert count_sources_sections(out) == 1 and "Smith" not in out and "nowhere.example" not in out
    assert out.endswith("- [2] https://b.example/y\n")
    again = ensure_sources_section(out, [], source_map=MAP)  # idempotent
    assert again == out


def test_ensure_sources_section_without_a_map_keeps_the_old_behavior():
    assert ensure_sources_section(BODY, ["https://u1", "https://u2"]).endswith("1. https://u1\n2. https://u2\n")
    with_list = BODY + "\n## References\n\n- https://model.example\n"
    assert ensure_sources_section(with_list, ["https://u1"]) == with_list
    assert ensure_sources_section(BODY, []) == BODY


def test_parse_source_map_accepts_the_trace_format_only():
    assert parse_source_map({"2": "https://b", "1": " https://a "}) == {1: "https://a", 2: "https://b"}
    assert parse_source_map({"x": "u", "3": "", "4": 5}) == {}
    assert parse_source_map(None) == {} and parse_source_map(["a"]) == {}


# ---- runner: trace.json -> final report ----------------------------------------------------------------------------


def _runner(tmp_path, report, trace):
    report_file = tmp_path / "task_report.md"
    report_file.write_text(report, encoding="utf-8")
    trace_file = tmp_path / "task_trace.json"
    trace_file.write_text(json.dumps(trace), encoding="utf-8")

    class Client:
        async def run(self, payload, on_event):
            return {"md": str(report_file), "json": str(trace_file)}

    settings = Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20)
    return ResearchRunner(settings=settings, gptr_client=Client())


async def _run(runner):
    async def noop(_):
        pass

    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="ring")
    return await runner.run_task(req=req, on_progress=noop, on_queue_update=noop)


CONTEXT = ["Source: https://a.example/x\nTitle: t\nContent: ring of 16 slots\n"]


async def test_runner_builds_references_from_the_map_and_drops_the_model_list(tmp_path):
    report = BODY + "\n## References\n\nDoe, J. (2021). Invented. https://nowhere.example\n"
    trace = {"content": {"context": CONTEXT, "source_map": {"1": MAP[1], "2": MAP[2], "3": MAP[3]}}}
    res = await _run(_runner(tmp_path, report, trace))
    assert res.success
    text = res.report_content
    assert count_sources_sections(text) == 1 and "Doe" not in text and "nowhere.example" not in text
    assert "- [1] https://a.example/x" in text and "### Other collected sources" in text and "- [2] https://b.example/y" in text
    assert res.quality["citations"] == {"cited": [1, 3], "invalid": [], "model_refs_removed": True}
    assert "sources_count: 3" in text


async def test_runner_counts_invalid_numbers_and_keeps_a_single_section_without_a_model_list(tmp_path):
    report = BODY + "\nExtra claim [7].\n"
    trace = {"content": {"context": CONTEXT, "source_map": {"1": MAP[1], "3": MAP[3]}}}
    res = await _run(_runner(tmp_path, report, trace))
    assert res.quality["citations"] == {"cited": [1, 3], "invalid": [7], "model_refs_removed": False}
    assert count_sources_sections(res.report_content) == 1


async def test_runner_without_a_map_keeps_the_old_sources_behavior(tmp_path):
    report = BODY + "\n## References\n\n- https://model.example/list\n"
    trace = {"content": {"context": CONTEXT, "sources": ["https://a.example/x"]}}
    res = await _run(_runner(tmp_path, report, trace))
    assert "https://model.example/list" in res.report_content and count_sources_sections(res.report_content) == 1
    assert "citations" not in res.quality
