"""MP-30 / R-4.1 in the bot: fact sheets from the trace, facts.json, Coverage status from the sheet, the position of Coverage."""

import json
import os

from app.config import Settings
from app.domain.coverage import apply_fact_status, move_coverage_before_conclusion, pct_from_statuses, status_from_count
from app.domain.facts import all_facts, collect_sheets, facts_json, llm_seconds, summarize
from app.domain.models import ResearchRequest, RunStatus
from app.services.runner import ResearchRunner

ASP = ["log replication", "leader election", "split-brain safety guarantees"]


def sheet(facts_by_aspect, **kw):
    facts = [{"aspect": a, "claim": "c", "value": "", "unit": "", "source": 1, "quote": "q"} for a, n in facts_by_aspect.items() for _ in range(n)]
    return {"query": "q", "kind": "research_report", "aspects": ASP, "facts": facts, "dropped": {"no_quote_match": 2}, "raw_count": len(facts) + 2,
            "seconds": 31.5, "error": None, "fit": {"facts": len(facts), "shown": len(facts), "quotes": True}, **kw}


def test_summary_counts_sheets_failures_and_dropped_reasons():
    trace = {"content": {"fact_sheets": [sheet({"log replication": 2}), sheet({}, error="empty", dropped={"empty_quote": 1})]}}
    sheets = collect_sheets(trace)
    s = summarize(sheets, True)
    assert s["facts_count"] == 2 and s["facts_dropped"] == {"no_quote_match": 2, "empty_quote": 1}
    assert s["fact_sheet"]["sheets"] == 2 and s["fact_sheet"]["failed"] == 1 and s["fact_sheet"]["errors"] == ["empty"]
    assert collect_sheets({}) == [] and collect_sheets({"content": {"fact_sheets": "x"}}) == []
    assert facts_json("r1", sheets)["facts_count"] == 2 and len(all_facts(sheets)) == 2


def test_llm_seconds_of_the_fact_sheet_calls():
    t = {"content": {"llm_calls": [{"kind": "fact_sheet", "duration_s": 20.25}, {"kind": "report", "duration_s": 40}, {"kind": "fact_sheet", "duration_s": 10}]}}
    assert abs(llm_seconds(t, "fact_sheet") - 30.25) < 0.1
    assert llm_seconds({}, "fact_sheet") == 0.0


REPORT = ("# Raft\n\nText [1].\n\n## Conclusion\n\nDone [1].\n\n## Coverage\n\n| Aspect | Status | Sources |\n|---|---|---|\n"
          "| Log replication | covered | [1] |\n| Leader election | covered | [1] |\n| Split-brain safety guarantees | partial | [1] |\n\n## References\n\n- [1] https://a.org\n")


def test_r41_coverage_after_conclusion_is_moved_before_it():
    out, info = move_coverage_before_conclusion(REPORT)
    assert info == {"before": "after_conclusion", "after": "before_conclusion", "moved": True}
    assert out.index("## Coverage") < out.index("## Conclusion") < out.index("## References")
    assert out.count("## Coverage") == 1 and "| Leader election | covered | [1] |" in out and "Done [1]." in out
    again, info2 = move_coverage_before_conclusion(out)
    assert again == out and info2["moved"] is False and info2["after"] == "before_conclusion"
    assert move_coverage_before_conclusion("# R\n\ntext\n")[1]["before"] == "no_section"
    assert move_coverage_before_conclusion("# R\n\n## Coverage\n\n| a | b |\n")[1]["before"] == "no_conclusion"


def test_status_by_the_number_of_facts_and_the_override_list():
    assert [status_from_count(n) for n in (0, 1, 2, 5)] == ["not in sources", "partial", "covered", "covered"]
    facts = sheet({"log replication": 3, "leader election": 1})["facts"]
    out, overridden, final = apply_fact_status(REPORT, ASP, facts)
    assert final == {"log replication": "covered", "leader election": "partial", "split-brain safety guarantees": "not in sources"}
    assert overridden == [{"aspect": "leader election", "model": "covered", "sheet": "partial"},
                          {"aspect": "split-brain safety guarantees", "model": "partial", "sheet": "not in sources"}]
    assert "| Leader election | partial | [1] |" in out and "| Split-brain safety guarantees | not in sources | [1] |" in out and "| Log replication | covered | [1] |" in out
    assert pct_from_statuses(final, 3) == 50.0 and pct_from_statuses({}, 0) is None
    assert apply_fact_status("# R\n", ASP, facts) == ("# R\n", [], {})


# ---- runner ---------------------------------------------------------------------------------------------------------------------

CONTEXT = "[1] Source: https://raft.github.io/raft.pdf | Tier: primary | Type: docs\nTitle: Raft\nContent: " + "x" * 200 + "\n"
RAFT_TOPIC = "Raft consensus protocol: log replication, leader election and split-brain safety guarantees"


async def _run(tmp_path, sheets, enabled=True, report=REPORT, run_id="run_fs"):
    rep = tmp_path / "r.md"
    rep.write_text(report, encoding="utf-8")
    content = {"context": [CONTEXT], "source_map": {"1": "https://raft.github.io/raft.pdf"}, "llm_calls": [{"kind": "fact_sheet", "duration_s": 12.5, "prompt_eval_count": 9000}]}
    if sheets is not None:
        content["fact_sheets"] = sheets
    trace = tmp_path / "t.json"
    trace.write_text(json.dumps({"events": [], "content": content}), encoding="utf-8")

    class Mock:
        async def run(self, payload, on_event):
            return {"md": str(rep), "json": str(trace)}

    os.environ["FACT_SHEET_ENABLED"] = "true" if enabled else "false"
    try:
        runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20), gptr_client=Mock())
        req = ResearchRequest(user_id=47, chat_id=47, status_msg_id=47, query=RAFT_TOPIC, run_id=run_id, profile_id="systems", report_type="research_report")

        async def noop(x):
            pass

        return await runner.run_task(req=req, on_progress=noop, on_queue_update=noop)
    finally:
        os.environ["FACT_SHEET_ENABLED"] = "false"


async def test_runner_with_a_sheet_writes_facts_json_counts_and_overrides_the_status(tmp_path):
    res = await _run(tmp_path, [sheet({"log replication": 3, "leader election": 1})])
    q = res.quality
    assert res.status == RunStatus.COMPLETED and q["facts_count"] == 4 and q["facts_dropped"] == {"no_quote_match": 2}
    assert q["fact_sheet"]["seconds"] == 12.5 and q["fact_sheet"]["sheets"] == 1 and q["fact_sheet"]["failed"] == 0
    assert q["coverage"]["position_before"] == "after_conclusion" and q["coverage"]["position_after"] == "before_conclusion" and q["coverage"]["position"] == "before_conclusion"
    assert [o["aspect"] for o in q["coverage"]["overridden"]] == ["leader election", "split-brain safety guarantees"] and q["coverage_pct"] == 50.0
    facts_files = list(tmp_path.glob("**/facts.json"))
    assert len(facts_files) == 1 and json.loads(facts_files[0].read_text())["facts_count"] == 4
    assert res.report_content.index("## Coverage") < res.report_content.index("## Conclusion")


async def test_runner_without_a_sheet_or_with_an_empty_one_is_degraded_not_failed(tmp_path):
    none = await _run(tmp_path, None, run_id="run_fs_none")
    assert none.success and none.status == RunStatus.DEGRADED and "no_fact_sheet" in none.quality["degraded_reasons"]
    empty = await _run(tmp_path, [sheet({}, error="empty")], run_id="run_fs_empty")
    assert empty.success and empty.status == RunStatus.DEGRADED and "no_fact_sheet" in empty.quality["degraded_reasons"]
    assert empty.quality["coverage"]["overridden"] == [] and empty.quality["coverage_pct"] == 83.3  # the model's statuses stay


async def test_runner_with_the_flag_off_behaves_as_before(tmp_path):
    res = await _run(tmp_path, None, enabled=False, run_id="run_fs_off")
    assert res.status == RunStatus.COMPLETED and "facts_count" not in res.quality and "fact_sheet" not in res.quality
    assert res.quality["coverage"]["overridden"] == [] and res.quality["coverage"]["position_after"] == "before_conclusion"


def test_summary_reports_truncated_and_the_distribution_is_read_from_the_trace():
    from app.domain.facts import collect_distribution, facts_json, summarize

    sheets = [{"facts": [{"source": 1}], "truncated": True, "seconds": 3, "raw_count": 5}]
    assert summarize(sheets, True)["fact_sheet"]["truncated"] is True
    assert summarize([{"facts": [{"source": 1}], "seconds": 3}], True)["fact_sheet"]["truncated"] is False
    trace = {"content": {"fact_distribution": [{"query": "a", "facts_given": 2}, "junk"]}}
    dist = collect_distribution(trace)
    assert dist == [{"query": "a", "facts_given": 2}] and collect_distribution({}) == []
    assert facts_json("r", sheets, dist)["distribution"] == dist and "distribution" not in facts_json("r", sheets)


def test_gap_search_summary_is_read_from_the_context_stats_record():
    from app.domain.context_analysis import gap_search_summary

    stats = [{"label": "q", "dropped": {}}, {"kind": "gap_search", "gap_search": {"queries": 3, "tavily_requests": 4, "urls": 7, "new_chunks": 9, "new_primary": 5,
                                                                                     "skipped_replay": 0, "facts_added": 6, "seconds": 41.2, "error": None, "query_texts": ["a"], "x": 1}}]
    got = gap_search_summary(stats)
    assert got and got["queries"] == 3 and got["new_primary"] == 5 and got["query_texts"] == ["a"] and "x" not in got
    assert gap_search_summary(None) is None and gap_search_summary([{"label": "q"}]) is None
