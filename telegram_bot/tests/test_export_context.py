"""Pure logic of scripts/export_context.py and the baseline additions of scripts/extract_metrics.py.

scripts/ is mounted by `make test` / scripts/test.sh at /scripts (next to telegram_bot/ on a host checkout).
"""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader, f"scripts/{name}.py not found under {ROOT}"
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ec = _load("export_context")
em = _load("extract_metrics")

REPORT = '---\nquery: "Raft consensus"\nprofile: "systems"\ntone: "Analytical"\nlanguage: "english"\n' \
         'report_type: "research_report"\ndate: "2026-10-15T10:55:40Z"\nquality:\n  truncated: false\n  max_prompt_tokens: 100\n---\n\n# Body\n'


def test_parse_frontmatter_reads_top_level_scalars_only():
    fm = ec.parse_frontmatter(REPORT)
    assert fm["query"] == "Raft consensus" and fm["report_type"] == "research_report"
    assert fm["date"] == "2026-10-15T10:55:40Z"
    assert "truncated" not in fm and "quality" not in fm  # nested / empty keys are skipped
    assert ec.parse_frontmatter("# no frontmatter") == {}


def test_build_record_has_the_agreed_fields_and_keeps_context_as_is():
    ctx = ["Source: a\nContent: x", "Source: b\nContent: y"]
    trace = {"content": {"context": ctx, "llm_calls": [{"kind": "report"}], "sources": ["https://a"]}}
    rec = ec.build_record("abc", ec.parse_frontmatter(REPORT), trace, "core:1", "bot:2", "f877b53", "outputs/x/report.md")
    assert list(rec)[:13] == ["run_id", "topic", "profile", "tone", "report_type", "core_image", "bot_image", "git",
                              "created_at", "context", "llm_calls", "sources", "report_path"][:13]
    assert rec["context"] == ctx and rec["llm_calls"] == [{"kind": "report"}] and rec["sources"] == ["https://a"]
    assert rec["topic"] == "Raft consensus" and rec["created_at"] == "2026-10-15T10:55:40Z"


def test_build_record_old_trace_without_llm_calls_or_frontmatter():
    rec = ec.build_record("abc", {}, {"content": {"query": "q", "context": "plain"}}, "c", "b", "g")
    assert rec["topic"] == "q" and rec["llm_calls"] == [] and rec["sources"] == [] and rec["context"] == "plain"


@pytest.mark.parametrize("ctx,n", [("abc", 3), (["ab", "cde", 5], 5), (None, 0), ({"x": 1}, 0)])
def test_context_chars(ctx, n):
    assert ec.context_chars(ctx) == n


def test_experiment_of_distinguishes_e2_and_e5():
    e2 = {"topic": ec.E2_TOPIC, "profile": "systems", "report_type": "research_report"}
    assert ec.experiment_of(e2) == "E2"
    assert ec.experiment_of({**e2, "report_type": "detailed_report"}) == "E5"
    assert ec.experiment_of({**e2, "profile": "hardware"}) == "-"


def test_render_index_sorted_by_experiment_then_date():
    base = {"profile": "systems", "tone": "Analytical", "report_type": "research_report", "context": "xx", "llm_calls": [1]}
    rows = [
        {**base, "run_id": "r3", "topic": ec.E2_TOPIC, "created_at": "2026-10-15T12:00:00Z", "report_path": "p3"},
        {**base, "run_id": "r1", "topic": ec.E2_TOPIC, "created_at": "2026-10-15T10:00:00Z", "report_path": "p1"},
        {**base, "run_id": "r0", "topic": "other", "created_at": "2026-10-15T09:00:00Z", "report_path": "p0"},
    ]
    idx = ec.render_index(rows)
    order = [line.split("|")[1].strip() for line in idx.splitlines() if line.startswith("| r") and "run_id" not in line]
    assert order == ["r1", "r3", "r0"]  # E2 (by date), then unknown "-"
    assert "| r1 | E2 | systems / Analytical / research_report | 2 | 1 | `p1` |" in idx


def test_find_run_dir(tmp_path):
    run = tmp_path / "2026-10-15" / "10-55_topic_abc12345"
    run.mkdir(parents=True)
    assert ec.find_run_dir("abc12345", outputs=tmp_path) == run
    assert ec.find_run_dir(str(run)) == run
    with pytest.raises(FileNotFoundError):
        ec.find_run_dir("zzz", outputs=tmp_path)


def test_classify_fact():
    assert em.classify_fact("0x4001300C") == "hex"
    assert em.classify_fact("io_uring_enter()") == "function"
    assert em.classify_fact("64 bytes") == "number_unit"
    assert em.classify_fact("100%") == "number_unit"
    assert em.classify_fact("readIdx") == "identifier"


def test_llm_call_stats_sums_by_kind_and_flags_near_window():
    calls = [
        {"kind": "subqueries", "prompt_eval_count": 3000, "eval_count": 100, "duration_s": 2.0, "num_ctx": 32768},
        {"kind": "report", "prompt_eval_count": 31744, "eval_count": 900, "duration_s": 100.5, "num_ctx": 32768},
        {"kind": "report", "prompt_eval_count": None, "eval_count": None, "duration_s": 1.0, "num_ctx": 32768},
        "garbage",
    ]
    by_kind, near = em.llm_call_stats(calls)
    assert by_kind["report"] == {"n": 2, "eval_count": 900, "duration_s": 101.5, "max_prompt_tokens": 31744}
    assert by_kind["subqueries"]["n"] == 1
    assert near == [{"kind": "report", "prompt_eval_count": 31744, "num_ctx": 32768}]
    assert em.llm_call_stats(None) == ({}, [])


def test_sources_heading_and_not_stated_patterns():
    text = "## References\n\n## Sources (collected automatically)\n### Conclusion\nNot stated in the collected sources; not stated in the collected sources"
    assert len(em.SOURCES_HEADING_RE.findall(text)) == 2
    assert len(em.NOT_STATED_RE.findall(text)) == 2


def test_extract_metrics_parses_subqueries_that_contain_brackets(tmp_path):
    import json

    queries = ["STM32 SPI baud rate BR[2:0] fPCLK", "STM32 SPI timing diagrams"]
    trace = {"events": [{"data": {"output": f"I will conduct my research based on the following queries: {queries}..."}}],
             "content": {"sources": [], "context": ["x"], "llm_calls": [{"kind": "report", "eval_count": 5}]}}
    (tmp_path / "trace.json").write_text(json.dumps(trace), encoding="utf-8")
    (tmp_path / "report.md").write_text("---\nduration_seconds: 10\nquality:\n  truncated: false\n---\n# R\n\n## Sources\n", encoding="utf-8")
    m = em.extract_metrics(str(tmp_path))
    assert m["subqueries_count"] == 2 and m["ascii_subquery_ratio"] == 1.0
    assert m["truncated"] is False and m["sources_sections"] == 1 and m["eval_count_total"] == 5
