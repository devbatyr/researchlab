"""Pure logic of scripts/replay_writer.py (MP-01): variants file, matrix, Ollama request/response, SUMMARY.

The render step needs the core image and the Ollama call needs a GPU; both are covered by the acceptance run.
scripts/ is mounted at /scripts by `make test` / scripts/test.sh (next to telegram_bot/ on a host checkout).
"""

import importlib.util
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("replay_writer", ROOT / "scripts" / "replay_writer.py")
assert _spec and _spec.loader
rw = importlib.util.module_from_spec(_spec)
sys.modules["replay_writer"] = rw
_spec.loader.exec_module(rw)

VARIANTS_YAML = """
variants:
  - label: prod
    core_image: img:1
    think: unset
  - label: nothink
    temperature: 0.2
    think: false
  - label: think
    bot_ref: some/ref
    think: "true"
"""


def test_parse_variants_defaults_and_yaml_booleans():
    prod, nothink, think = rw.parse_variants(yaml.safe_load(VARIANTS_YAML))
    assert (prod.label, prod.core_image, prod.bot_ref, prod.temperature, prod.think) == ("prod", "img:1", None, None, "unset")
    assert nothink.think == "false" and nothink.temperature == 0.2 and nothink.core_image is None  # YAML `false` is a bool
    assert think.think == "true" and think.bot_ref == "some/ref"


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"variants": []},
        {"variants": [{"label": ""}]},
        {"variants": [{"label": "bad label"}]},
        {"variants": [{"label": "a"}, {"label": "a"}]},
        {"variants": [{"label": "a", "think": "maybe"}]},
        {"variants": [{"label": "a", "temperature": "hot"}]},
    ],
)
def test_parse_variants_rejects_bad_files(data):
    with pytest.raises(ValueError):
        rw.parse_variants(data)


def test_build_matrix_is_contexts_times_variants_times_repeats():
    variants = rw.parse_variants(yaml.safe_load(VARIANTS_YAML))[:2]
    jobs = rw.build_matrix(["r1", "r2", "r3"], variants, 2)
    assert len(jobs) == 3 * 2 * 2
    assert jobs[0].slug == "r1__prod__k1" and jobs[-1].slug == "r3__nothink__k2"
    assert len({j.slug for j in jobs}) == len(jobs)
    with pytest.raises(ValueError):
        rw.build_matrix(["r1"], variants, 0)


def test_detailed_report_is_not_supported_in_wave_0():
    with pytest.raises(ValueError, match="не поддерживается в волне 0"):
        rw.check_supported({"run_id": "p7urhfrj", "report_type": "detailed_report"})
    rw.check_supported({"run_id": "x", "report_type": "research_report"})


def test_temperature_defaults_to_the_recorded_report_call():
    prod = rw.Variant("prod")
    calls = [{"kind": "subqueries", "temperature": 0.6}, {"kind": "report", "temperature": 0.35}]
    assert rw.pick_report_call(calls)["temperature"] == 0.35
    assert rw.effective_temperature(prod, rw.pick_report_call(calls)) == 0.35
    assert rw.effective_temperature(rw.Variant("t", temperature=0.0), rw.pick_report_call(calls)) == 0.0  # 0 is a value
    assert rw.effective_temperature(prod, None, fallback=0.4) == 0.4
    assert rw.pick_report_call([]) is None and rw.pick_report_call(None) is None


MSGS = [{"role": "system", "content": "role", "extra": "dropped"}, {"role": "user", "content": "prompt"}]


def test_ollama_request_think_unset_sends_no_think_field():
    body = rw.build_ollama_request("gemma4:12b", MSGS, 32768, 0.35, "unset")
    assert body == {
        "model": "gemma4:12b",
        "messages": [{"role": "system", "content": "role"}, {"role": "user", "content": "prompt"}],
        "stream": False,
        "options": {"num_ctx": 32768, "temperature": 0.35},
    }
    assert "think" not in body and "num_predict" not in body["options"]


@pytest.mark.parametrize("think,expected", [("false", False), ("true", True)])
def test_ollama_request_think_false_and_true(think, expected):
    body = rw.build_ollama_request("m", MSGS, 100, 0.1, think)
    assert body["think"] is expected and body["stream"] is False
    with pytest.raises(ValueError):
        rw.build_ollama_request("m", MSGS, 100, 0.1, "auto")


def test_parse_ollama_response_with_and_without_thinking_and_counters():
    full = rw.parse_ollama_response({
        "message": {"content": "report", "thinking": "abcde"},
        "prompt_eval_count": 14000, "eval_count": 7000, "total_duration": 120_400_000_000,
    })
    assert full == {"content": "report", "thinking_chars": 5, "prompt_eval_count": 14000, "eval_count": 7000,
                    "ollama_total_s": 120.4}
    bare = rw.parse_ollama_response({"message": {"content": "x"}})
    assert bare["thinking_chars"] == 0 and bare["prompt_eval_count"] is None and bare["ollama_total_s"] is None
    assert rw.parse_ollama_response({})["content"] == ""


def test_context_text_and_source_lines():
    assert rw.context_text({"context": ["Source: https://a\nContent: x"]}) == "Source: https://a\nContent: x"
    assert rw.context_text({"context": "plain"}) == "plain"
    assert rw.source_lines("Source: https://b\nx\nSource: https://a\nSource: https://b") == ["https://a", "https://b"]


def test_is_git_ref(tmp_path):
    assert rw.is_git_ref("feat/x") is True
    assert rw.is_git_ref(str(tmp_path)) is False
    assert rw.is_git_ref(None) is False


def _meta(variant, run_id="r1", k=1, **over):
    base = {"experiment": "E1", "run_id": run_id, "variant": variant, "repeat": k, "think": "unset",
            "prompt_chars": 57000, "prompt_eval_count": 14000, "eval_count": 7000, "thinking_chars": 0,
            "duration_s": 100.0, "report_chars": 15000, "truncated": False, "ungrounded": 3,
            "must_mention_pct": 80.0, "nc_patterns": 0, "off_topic_sections": 0}
    base.update(over)
    return base


def test_mean_sd_formats_and_skips_missing():
    assert rw._mean_sd([10, 20]) == "15.0 ± 5.0 (min 10, max 20, n=2)"
    assert rw._mean_sd([None, 4]) == "4.0 ± 0.0 (min 4, max 4, n=1)"
    assert rw._mean_sd([]) == "-" and rw._mean_sd([None]) == "-"


def test_render_summary_has_row_per_job_and_stats_per_variant():
    metas = [
        _meta("prod", "r1", eval_count=8000, duration_s=120.0),
        _meta("prod", "r2", eval_count=6000, duration_s=80.0, truncated=True),
        _meta("nothink", "r1", think="false", eval_count=300, thinking_chars=0, duration_s=10.0, must_mention_pct=None),
    ]
    md = rw.render_summary("lbl", metas, total_s=600)
    assert md.startswith("# Replay lbl") and "общее время 10.0 мин" in md
    rows = [line for line in md.splitlines() if line.startswith("| E1 |")]
    assert len(rows) == 3
    assert "### prod (think=unset, n=2)" in md and "### nothink (think=false, n=1)" in md
    assert "| eval_count | 7000.0 ± 1000.0 (min 6000, max 8000, n=2) |" in md
    assert "| truncated (шт.) | 1 из 2 |" in md
    assert "| must_mention_pct | - |" in md  # variant without a golden score


# ---- --stream (PU-0.1) ------------------------------------------------------------------------------------------------


def _chunk(content="", thinking="", done=False, **extra):
    msg = {"role": "assistant", "content": content}
    if thinking:
        msg["thinking"] = thinking
    return {"message": msg, "done": done, **extra}


FINAL = {"prompt_eval_count": 14000, "eval_count": 7000, "total_duration": 150_500_000_000}


def test_stream_request_has_stream_true_and_empty_tools_only_when_streaming():
    streamed = rw.build_ollama_request("m", MSGS, 100, 0.35, "unset", stream=True)
    assert streamed["stream"] is True and streamed["tools"] == []
    assert "think" not in streamed and streamed["options"] == {"num_ctx": 100, "temperature": 0.35}
    plain = rw.build_ollama_request("m", MSGS, 100, 0.35, "unset")
    assert plain["stream"] is False and "tools" not in plain
    assert rw.build_ollama_request("m", MSGS, 100, 0.35, "false", stream=True)["think"] is False


def test_assemble_stream_joins_content_and_thinking_separately():
    chunks = [_chunk(thinking="think "), _chunk(thinking="more"), _chunk(content="Hello "), _chunk(content="world"),
              _chunk(done=True, **FINAL)]
    out = rw.assemble_stream(chunks)
    assert out == {"content": "Hello world", "thinking_chars": 10, "prompt_eval_count": 14000, "eval_count": 7000,
                   "ollama_total_s": 150.5}


def test_assemble_stream_only_thinking_gives_empty_content():
    out = rw.assemble_stream([_chunk(thinking="a" * 50), _chunk(thinking="b" * 50), _chunk(done=True, **FINAL)])
    assert out["content"] == "" and out["thinking_chars"] == 100 and out["eval_count"] == 7000


def test_assemble_stream_counters_come_from_the_final_chunk_only():
    chunks = [_chunk(content="x", prompt_eval_count=1, eval_count=1), _chunk(content="y"),
              _chunk(done=True, **FINAL)]
    out = rw.assemble_stream(chunks)
    assert (out["prompt_eval_count"], out["eval_count"]) == (14000, 7000)
    assert out["content"] == "xy"


def test_assemble_stream_without_done_chunk_or_with_nothing():
    out = rw.assemble_stream([_chunk(content="partial")])
    assert out["content"] == "partial" and out["prompt_eval_count"] is None and out["ollama_total_s"] is None
    assert rw.assemble_stream([]) == {"content": "", "thinking_chars": 0, "prompt_eval_count": None,
                                      "eval_count": None, "ollama_total_s": None}


def test_summary_counts_empty_content_per_variant_and_shows_stream_mode():
    metas = [
        _meta("prod", "r1", report_chars=0, empty_content=True, stream=True),
        _meta("prod", "r2", empty_content=False, stream=True),
        _meta("prod", "r3", empty_content=False, stream=True),
        _meta("nothink", "r1", think="false", empty_content=False, stream=True),
    ]
    md = rw.render_summary("lbl", metas, total_s=60)
    assert "(stream=true)" in md
    assert "| пустых content | 1 из 3 (33.3 %) |" in md and "| пустых content | 0 из 1 (0.0 %) |" in md


# ---- --context-chars (MP-32 thin context) ---------------------------------------------------------------------------


def _docs(*sizes):
    return "\n\n".join(f"Source: http://x/{i}\nTitle: t\nContent: " + "a" * n for i, n in enumerate(sizes))


def test_trim_context_keeps_whole_documents_that_fit():
    text = _docs(100, 200, 300)
    first_two = text[: text.index("Source: http://x/2")].rstrip("\n")
    assert rw.trim_context(text, None) == text
    assert rw.trim_context(text, len(text)) == text
    assert rw.trim_context(text, len(text) - 1) == first_two
    assert rw.trim_context(text, len(first_two) + 2) == first_two  # the third document does not fit
    cut = rw.trim_context(text, 150)
    assert cut.startswith("Source: http://x/0") and len(cut) < 150 and "http://x/1" not in cut


def test_trim_context_cuts_hard_when_not_even_the_first_document_fits():
    text = _docs(1000, 10)
    assert rw.trim_context(text, 200) == text[:200]
    assert rw.trim_context("no sources marker at all " * 20, 50) == ("no sources marker at all " * 20)[:50]


def test_trim_context_never_splits_inside_a_document():
    text = _docs(*[500] * 10)
    for limit in (700, 1200, 2500, 4000):
        cut = rw.trim_context(text, limit)
        assert len(cut) <= limit
        assert cut.count("Source: ") == len(re.findall(r"a{500}", cut))


def test_has_conclusion_matches_headings_only():
    assert rw.has_conclusion("# T\n\n## Conclusion\n\nText")
    assert rw.has_conclusion("## 7. Conclusions\n")
    assert rw.has_conclusion("### Conclusion")
    assert not rw.has_conclusion("In conclusion, the ring is fast.\n## References")
    assert not rw.has_conclusion("## Summary\n")


def test_summary_shows_conclusion_column_and_count():
    metas = [_meta("ph1", "r1", has_conclusion=True), _meta("ph1", "r2", has_conclusion=False), _meta("old", "r1")]
    md = rw.render_summary("lbl", metas)
    assert "| ## Conclusion |" in md
    assert "| есть `## Conclusion` | 1 из 2 |" in md
    assert [line for line in md.splitlines() if line.startswith("| E1 | r1 | old")][0].endswith("| - |")


# ---- --kind subqueries (phase 3) ---------------------------------------------------------------------------------------


def test_parse_queries_reads_the_list_and_tolerates_text_around_it():
    assert rw.parse_queries('["a b c", "d e f"]') == ["a b c", "d e f"]
    assert rw.parse_queries('Here you go:\n```json\n["x y z", "q w e"]\n```') == ["x y z", "q w e"]
    assert rw.parse_queries('"one two three"\n"four five six"') == ["one two three", "four five six"]  # not a valid list
    assert rw.parse_queries("no queries here") == []
    assert rw.parse_queries('["", "  ", "ok words here"]') == ["ok words here"]


def test_query_stats_counts_words_operators_and_near_duplicates():
    stats = rw.query_stats([
        "raft leader election timeout",           # 4 words
        'raft "leader election" timeout',          # quotes -> operator flag; same word set as the first -> repeat
        "site:github.com raft log replication",    # operator
        "raft AND paxos comparison",               # operator
        "split brain safety guarantee",            # clean, different
        "raft term vote persistence",
    ])
    assert stats["n"] == 6
    assert stats["words"] == [4, 4, 4, 4, 4, 4]
    assert stats["with_operators"] == 3
    assert stats["repeats"] == 1
    assert rw.query_stats([])["words"] == []
    assert rw.query_stats(["a long-term plan - not an operator"])["with_operators"] == 0
    assert rw.query_stats(["read -x flag"])["with_operators"] == 1  # a minus operator before a word
    assert rw.query_stats(["lock free queue and overhead or latency"])["with_operators"] == 0  # lower-case words are text
    assert rw.query_stats(["PCI SIG OR PCIe base"])["with_operators"] == 1  # upper-case OR is an operator


def test_subqueries_summary_has_rates_per_variant_and_the_lists():
    def meta(variant, queries):
        return {"run_id": "r1", "experiment": "E3", "variant": variant, "repeat": 1, "queries": queries,
                "stats": rw.query_stats(queries)}

    md = rw.render_subqueries_summary("lbl", [meta("ph2", ['"raft" AND log', "leader election timeout raft"]),
                                              meta("ph3", ["raft leader election", "raft log replication safety"])], 120)
    assert "### E3 r1 / ph2 / k1" in md and "- leader election timeout raft" in md
    assert "| ph2 | 1 | 2 | 3.5 | 4 | 1 из 2 (50 %) | 0 из 2 (0 %) |" in md
    assert "| ph3 | 1 | 2 | 3.5 | 4 | 0 из 2 (0 %) | 0 из 2 (0 %) |" in md


# ---- MP-20 in the replay: core numbering + bot postprocessing --------------------------------------------------------


@pytest.mark.parametrize("text,expected", [
    ("The ring is lock-free (Smith, 2023).", 1),
    ("As shown by Smith et al. and (Brown and Lee, 2021).", 2),
    ("See [Smith 2023] and [Jones et al., 2019].", 2 + 1),   # two bracket forms + the 'et al.' inside the second
    ("Smith, J. (2020). A made up paper. https://x.example", 1),
    ("Cite as [1] and [2][5]; the year 2023 and Version 4.2 are fine; (see section 2023).", 0),
    ("", 0),
])
def test_count_author_year_finds_author_year_citations_and_apa_lines(text, expected):
    assert rw.count_author_year(text) == expected


REPORT = ("# T\n\nThe ring has 16 slots [1]. Producers use CAS [1][2]. Bad one [9].\n\n## Conclusion\n\nDone [2].\n\n"
          "## References\n\nDoe, J. (2021). Invented. https://nowhere.example\n")
MAP = {"1": "https://a.example/x", "2": "https://b.example/y", "3": "https://c.example/z"}


def test_postprocess_with_a_map_drops_the_model_list_and_builds_references_from_the_map():
    post = rw.postprocess(REPORT, "ctx", {"context": ["Source: https://a.example/x\nTitle: t\nContent: 16 slots"]}, MAP)
    final = post["final"]
    assert final.count("## References") == 1 and "Doe" not in final and "nowhere.example" not in final
    assert "- [1] https://a.example/x" in final and "### Other collected sources" in final and "- [3] https://c.example/z" in final
    assert (post["cited_n"], post["invalid_n"], post["model_refs_removed"], post["model_refs_present"]) == (2, [9], True, True)
    assert post["has_references"] is True and post["source_map_size"] == 3
    assert post["author_year_raw"] == 1  # the APA line of the raw text
    assert post["has_conclusion"] is True


def test_postprocess_without_a_map_keeps_the_old_path_and_still_counts_citations():
    post = rw.postprocess(REPORT, "Source: https://a.example/x\nTitle: t", {"context": ["Source: https://a.example/x\nTitle: t"]}, None)
    assert "nowhere.example" in post["final"]  # the model's list stays on the old path
    assert (post["cited_n"], post["invalid_n"], post["model_refs_removed"], post["model_refs_present"]) == (3, [], False, True)
    assert post["has_references"] is True and post["source_map_size"] == 0


def test_summary_has_citation_rows_only_when_the_runs_carry_them():
    def m(**over):
        return _meta("ph4", cited_n=5, invalid_n=[], model_refs_present=False, has_references=True, author_year_raw=0, **over)

    md = rw.render_summary("l", [m(), _meta("ph4", cited_n=3, invalid_n=[9], model_refs_present=True, has_references=True,
                                          author_year_raw=2)])
    assert "| процитировано разных [n] | 4.0 ± 1.0 (min 3, max 5, n=2) |" in md
    assert "| несуществующих [n] (сумма) | 1 |" in md
    assert "| модельный список источников до удаления | 1 из 2 |" in md
    assert "| ровно один раздел источников в итоге | 2 из 2 |" in md and "| авторы/годы в сыром тексте (сумма) | 2 |" in md
    assert "процитировано" not in rw.render_summary("l", [_meta("old")])
