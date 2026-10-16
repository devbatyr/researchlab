"""Tests for the pure logic of scripts/prompt_render.py (MP-04).

The core-dependent part (render_combo) needs the gpt-researcher image and is covered by the dump itself, not here.
scripts/ and helm/ are not part of the test image: `make test` / scripts/test.sh mount them at /scripts and /helm;
on a host checkout they are found next to telegram_bot/.
"""

import importlib.util
import json
import re
import sys
from datetime import timezone
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("prompt_render", ROOT / "scripts" / "prompt_render.py")
assert _SPEC and _SPEC.loader, f"scripts/prompt_render.py not found under {ROOT}"
pr = importlib.util.module_from_spec(_SPEC)
sys.modules["prompt_render"] = pr
_SPEC.loader.exec_module(pr)

RECOMMENDED = {
    "systems": "Analytical",
    "hardware": "Objective",
    "local_ai": "Explanatory",
    "due_diligence": "Critical",
    "general": "Analytical",
}
TONES = ("Objective", "Critical", "Explanatory", "Analytical")


def test_baseline_combos_cover_matrix_without_duplicates():
    combos = pr.build_baseline_combos(RECOMMENDED, TONES)
    assert len(combos) == len(set(combos)) == 18  # 5x3 + 4 tones - the shared systems/Analytical/research_report
    assert pr.Combo("systems", "Analytical", "research_report") in combos
    for rt in pr.BASELINE_REPORT_TYPES:
        for profile, tone in RECOMMENDED.items():
            assert pr.Combo(profile, tone, rt) in combos
    for tone in TONES:
        assert pr.Combo("systems", tone, "research_report") in combos
    assert len({c.slug for c in combos}) == len(combos)


def test_baseline_combos_keep_profile_order_first():
    combos = pr.build_baseline_combos(RECOMMENDED, TONES)
    assert [c.profile for c in combos[:3]] == ["systems"] * 3
    assert combos[3].profile == "hardware"


def test_parse_combo():
    assert pr.parse_combo("hardware:Objective:detailed_report") == pr.Combo("hardware", "Objective", "detailed_report")
    for bad in ("hardware", "a:b", "a:b:c:d", "a::c"):
        with pytest.raises(ValueError):
            pr.parse_combo(bad)


def test_trace_contexts_accept_list_string_and_missing():
    assert pr.trace_contexts({"content": {"context": ["a", "", 3, "b"]}}) == ["a", "b"]
    assert pr.trace_contexts({"content": {"context": "single"}}) == ["single"]
    assert pr.trace_contexts({"content": {"context": ""}}) == []
    assert pr.trace_contexts({"content": {}}) == []
    assert pr.trace_contexts({}) == []


def test_pick_context():
    assert pr.pick_context(["only"]) == "only"
    assert pr.pick_context(["short", "the longest one", "mid"]) == "the longest one"
    assert pr.pick_context(["short", "the longest one"], index=0) == "short"
    with pytest.raises(ValueError):
        pr.pick_context([])


def test_camel_to_env():
    assert pr.camel_to_env("ollamaNumCtx") == "OLLAMA_NUM_CTX"
    assert pr.camel_to_env("runIdleTimeoutS") == "RUN_IDLE_TIMEOUT_S"
    assert pr.camel_to_env("scraper") == "SCRAPER"
    assert pr.env_from_config({"maxIterations": 4, "curateSources": "false"}) == {
        "MAX_ITERATIONS": "4",
        "CURATE_SOURCES": "false",
    }


def test_env_mapping_matches_helm_configmap():
    """Every `config.<key>` in the ConfigMap template must map to the env name the template uses."""
    template = ROOT / "helm" / "researchlab" / "templates" / "configmap.yaml"
    values = yaml.safe_load((ROOT / "helm" / "researchlab" / "values.yaml").read_text(encoding="utf-8"))["config"]
    pairs = re.findall(r"^  (\w+): \{\{ \.Values\.config\.(\w+)", template.read_text(encoding="utf-8"), re.M)
    assert pairs, "no ConfigMap entries parsed"
    for env_name, values_key in pairs:
        assert pr.camel_to_env(values_key) == env_name
        assert values_key in values
    assert {env for env, _ in pairs} == set(pr.env_from_config(values))


def test_context_budget_matches_patch_7a_arithmetic():
    assert pr.context_budget_chars({}) == 49152  # 32768 * 0.5 * 3.0
    assert pr.context_budget_chars({"OLLAMA_NUM_CTX": "16384", "PROMPT_CONTEXT_SHARE": "0.25", "CHARS_PER_TOKEN": "4"}) == 16384


def test_requested_subqueries():
    assert pr.requested_subqueries('Write 4 google search queries to search online ... "task"') == 4
    assert pr.requested_subqueries("Write 3 google search queries") == 3
    assert pr.requested_subqueries('Write 4 search queries to find information on the following task: "t"') == 4  # phase 3
    assert pr.requested_subqueries("something else") is None


def test_fence_is_longer_than_inner_backticks():
    assert pr.fence_for("plain") == "```"
    assert pr.fence_for("a ``` b") == "````"
    assert pr.fence_for("x ````` y ` z") == "``````"


def test_assert_patched_core(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "CORE_DIR", tmp_path)
    inside = tmp_path / "gpt_researcher" / "__init__.py"
    pr.assert_patched_core(str(inside), "x\n" + pr.PATCH_MARKER + "\n")
    with pytest.raises(RuntimeError, match="expected"):
        pr.assert_patched_core("/usr/local/lib/python3.11/site-packages/gpt_researcher/__init__.py", pr.PATCH_MARKER)
    with pytest.raises(RuntimeError, match="no researchlab patches"):
        pr.assert_patched_core(str(inside), "unpatched source")


def test_fixed_date_classes():
    fixed_date, fixed_datetime = pr._fixed_date_classes("2026-01-02")
    assert str(fixed_date.today()) == "2026-01-02"
    assert fixed_datetime.now(timezone.utc).strftime("%B %d, %Y") == "January 02, 2026"
    assert fixed_datetime.now().tzinfo is None


def test_recorder_replies_match_what_the_core_parses():
    rec = pr._Recorder()
    user = [{"role": "user", "content": 'Write 5 google search queries to search online ... "t"'}]
    assert len(json.loads(rec.reply_for("subqueries", user))) == 5
    assert len(json.loads(rec.reply_for("subqueries_subtopic", user))) == 5
    assert rec.reply_for("draft_titles", user).startswith("### ")
    assert rec.reply_for("report", user) == "STUB"


def _result(report_chars=100, context="ctx"):
    calls = [
        pr.CallRecord("subqueries", [{"role": "system", "content": "sys"}, {"role": "user", "content": "Write 4 google search queries"}],
                      {"model": "m", "temperature": 0.6}),
        pr.CallRecord("report", [{"role": "system", "content": "role"}, {"role": "user", "content": "u" * report_chars}],
                      {"model": "m", "temperature": 0.35}),
    ]
    return pr.RenderResult(calls, "instr" * 3, ["q1", "q2", "q3", "q4"], context_chars_in_prompt=len(context))


def test_render_result_carries_the_core_source_map():
    res = _result()
    assert res.source_map == {}
    res.source_map = {1: "https://a", 2: "https://b"}
    assert res.source_map[2] == "https://b"


def test_render_result_properties():
    res = _result()
    assert res.requested_subqueries == 4
    assert res.first("report").chars("user") == 100
    assert res.first("report").total_chars == 104
    assert res.first("missing") is None


def test_render_markdown_has_sizes_header_and_safe_fences():
    res = _result()
    res.calls[1].messages[1]["content"] = "before ``` inside ``` after"
    meta = pr.DumpMeta(pr.Combo("systems", "Analytical", "research_report"), "Analytical", "topic", "stub", 3,
                       "registry/core:1.2.3", "abc1234", "2026-01-02")
    md = pr.render_markdown(meta, res)
    assert md.startswith("# Prompt dump: systems / Analytical / research_report")
    for expected in ("| core image | registry/core:1.2.3 |", "| git | abc1234 |", "| report_instructions | 15 chars |",
                     "| subqueries requested from the LLM | 4 |", "(recommended for the profile)",
                     "| 2 | report | 4 | 27 | 31 | 0.35 | m |", "### user (27 chars)"):
        assert expected in md
    assert "````text\nbefore ``` inside ``` after\n````" in md


def test_render_index_rows():
    res = _result(report_chars=500, context="c" * 100)
    idx = pr.render_index("lbl", "img", "git", [(pr.Combo("systems", "Analytical", "research_report"), res)])
    assert "| systems / Analytical / research_report | 15 | 500 | 400 | 4 | systems__analytical__research_report.md |" in idx
