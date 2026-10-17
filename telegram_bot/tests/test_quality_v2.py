"""MP-42 (stale / weak cited sources, banner line) and MP-45 (quality v2 fields, degraded, /history string)."""

import json

from app.config import Settings
from app.domain.grounding import strip_grounding_annotations
from app.domain.models import ResearchRequest, RunStatus
from app.services.quality import (
    add_sources_banner,
    citations_per_1k,
    history_quality_str,
    parse_source_headers,
    quality_v2,
    source_flags,
    sources_banner_line,
)
from app.services.runner import ResearchRunner

BODY = "x" * 200
DPDK_NEW = "https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html"
DPDK_OLD = "http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html"
LWN = "https://lwn.net/Articles/879724"
MAIL = "https://mails.dpdk.org/archives/dev/2019-January/123477.html"
CONTEXT = (
    f"[1] Source: {DPDK_NEW} | Tier: primary | Type: docs | Version: 21.02\nTitle: Ring 21.02.0 documentation\nContent: {BODY}\n\n"
    f"[2] Source: {DPDK_OLD} | Tier: primary | Type: docs | Version: 16.04\nTitle: Ring 16.04.0 documentation\nContent: {BODY}\n\n"
    f"[3] Source: {MAIL} | Tier: secondary | Type: mailing-list (proposal, may not be merged) | Version: 2019\nTitle: [PATCH]\nContent: {BODY}\n\n"
    f"[4] Source: {LWN} | Tier: secondary | Type: article (may describe unmerged proposals)\nTitle: LWN\nContent: {BODY}\n\n"
    f"[5] Source: https://example.com/x | Tier: community | Type: other\nTitle: X\nContent: {BODY}\n"
)
SMAP = {1: DPDK_NEW, 2: DPDK_OLD, 3: MAIL, 4: LWN, 5: "https://example.com/x"}


# ---- MP-42 ----------------------------------------------------------------------------------------------------------------------


def test_headers_are_parsed_with_type_version_and_old_marker():
    h = parse_source_headers([CONTEXT + "\n[6] Source: https://a.org/o | Tier: primary | Type: docs | Version: 1.7 (old)\nTitle: t\nContent: c\n"])
    assert h[DPDK_NEW]["version"] == "21.02" and h[DPDK_NEW]["old"] is False and h[DPDK_NEW]["tier"] == "primary"
    assert h[MAIL]["type"] == "mailing-list" and h[LWN]["type"] == "article" and h[LWN]["version"] is None
    assert h["https://a.org/o"]["version"] == "1.7" and h["https://a.org/o"]["old"] is True


def test_stale_and_weak_are_only_the_cited_sources():
    flags = source_flags([CONTEXT], SMAP, [1, 2, 4])
    assert flags["stale_sources"] == [{"n": 2, "url": DPDK_OLD, "version": "16.04", "newest_version": "21.02"}]
    assert flags["weak_sources"] == [{"n": 4, "url": LWN, "type": "article"}]  # [3] is a proposal but not cited
    both = source_flags([CONTEXT], SMAP, [3, 4, 9])
    assert [w["n"] for w in both["weak_sources"]] == [3, 4] and both["stale_sources"] == []  # [9] is not in the map: ignored


def test_the_old_marker_alone_makes_a_source_stale():
    ctx = "[1] Source: https://doc.dpdk.org/api-1.7/x.html | Tier: primary | Type: docs | Version: 1.7 (old)\nTitle: t\nContent: c\n"
    flags = source_flags([ctx], {1: "https://doc.dpdk.org/api-1.7/x.html"}, [1])
    assert flags["stale_sources"] == [{"n": 1, "url": "https://doc.dpdk.org/api-1.7/x.html", "version": "1.7", "newest_version": None}]


def test_traces_without_header_metadata_give_no_block_and_no_error():
    plain = f"Source: {DPDK_OLD}\nTitle: t\nContent: {BODY}\n\n[2] Source: {LWN}\nTitle: t\nContent: {BODY}\n"
    assert parse_source_headers([plain]) == {}
    flags = source_flags([plain], {1: DPDK_OLD, 2: LWN}, [1, 2])
    assert flags == {"stale_sources": [], "weak_sources": []}
    assert sources_banner_line([], []) == "" and add_sources_banner("# R\n", "") == "# R\n"


def test_banner_line_format_and_idempotent_removal():
    flags = source_flags([CONTEXT], SMAP, [1, 2, 3, 4])
    line = sources_banner_line(flags["stale_sources"], flags["weak_sources"])
    assert line == ("> ⚠️ **Warning: weak sources.** Sources older than the newest found: [2] dpdk.readthedocs.org 16.04 (newest 21.02); "
                    "proposals / articles: [3], [4]")
    only_weak = sources_banner_line([], flags["weak_sources"])
    assert only_weak.endswith("proposals / articles: [3], [4]") and "older" not in only_weak
    out = add_sources_banner("# Report\n\nText [1].\n", line)
    assert out.startswith(line + "\n\n# Report")
    assert strip_grounding_annotations(out).lstrip("\n") == "# Report\n\nText [1].\n"
    with_fact_banner = add_sources_banner("> ⚠️ **Fact check:** 1 values not found: `x` (marked in text).\n\n# R\n", line)
    assert with_fact_banner.splitlines()[1].startswith("> ⚠️ **Fact check:**")


# ---- MP-45 ----------------------------------------------------------------------------------------------------------------------


def test_citations_per_1k_is_citation_marks_per_thousand_words():
    text = "word " * 95 + "cited [1] and [2][3] and [2, 4]."  # 103 words, 5 citation numbers
    assert citations_per_1k(text) == round(1000 * 5 / 103, 2) == 48.54
    assert citations_per_1k("no citations at all in this text") == 0.0
    assert citations_per_1k("") == 0.0
    banner = "> ⚠️ **Fact check:** 1 values `a[1]` (marked in text).\n\n"
    assert citations_per_1k(banner + "word " * 100 + "[1]") == citations_per_1k("word " * 100 + "[1]")
    assert citations_per_1k("```\nx[1] y[2]\n```\nword " * 3) == 0.0  # code is not a citation
    assert citations_per_1k("word " * 100 + "[1]\n\n## References\n\n- [1] https://a.org\n- [2] https://b.org\n") == citations_per_1k("word " * 100 + "[1]")


def test_quality_v2_fields():
    ctx_block = {"primary_share": 0.37, "sources": 5}
    v2 = quality_v2("text [1]. more [2]. " + "word " * 100, [CONTEXT], SMAP, [1, 2], 4, ctx_block)
    assert v2["citations_per_1k"] == round(1000 * 2 / 104, 2) == 19.23
    assert v2["uncited_facts"] == 4 and v2["primary_share"] == 0.37  # taken from quality.context, not recomputed
    assert v2["stale_sources_count"] == 1 and v2["weak_sources_count"] == 0 and v2["stale_sources"][0]["n"] == 2
    assert v2["judge_unsupported"] is None
    empty = quality_v2("text", [], {}, [], 0, None)
    assert empty["primary_share"] is None and empty["stale_sources"] == [] and empty["weak_sources_count"] == 0 and empty["citations_per_1k"] == 0.0


# ---- /history -------------------------------------------------------------------------------------------------------------------


def test_history_string_shows_the_three_fields_and_a_dash_for_null_or_missing():
    assert history_quality_str({"citations_per_1k": 12.5, "primary_share": 0.337, "judge_unsupported": 2}) == " | 📎 12.5/1k | 🏛 34% | ⚖️ 2"
    assert history_quality_str({"citations_per_1k": 70.8, "primary_share": 0.0, "judge_unsupported": None}) == " | 📎 70.8/1k | 🏛 0% | ⚖️ —"
    assert history_quality_str({}) == " | 📎 — | 🏛 — | ⚖️ —"  # a run from before MP-45
    assert history_quality_str(None) == " | 📎 — | 🏛 — | ⚖️ —"
    assert history_quality_str({"citations_per_1k": 0, "primary_share": None}) == " | 📎 0/1k | 🏛 — | ⚖️ —"


# ---- runner ---------------------------------------------------------------------------------------------------------------------


async def _run(tmp_path, report_text, smap, context=CONTEXT, run_id="run_v2"):
    report = tmp_path / "r.md"
    report.write_text(report_text, encoding="utf-8")
    trace = tmp_path / "t.json"
    trace.write_text(json.dumps({"events": [], "content": {"context": [context], "source_map": {str(k): v for k, v in smap.items()},
                                                          "llm_calls": [{"kind": "x", "prompt_eval_count": 9000}]}}), encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            return {"md": str(report), "json": str(trace)}

    runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20), gptr_client=MockGPTRClient())
    req = ResearchRequest(user_id=44, chat_id=44, status_msg_id=44, query="ring", run_id=run_id, profile_id="systems", report_type="research_report")

    async def _noop(x):
        pass

    return await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)


GOOD = "# Ring\n\nThe ring is lockless [1]. An older doc says otherwise [2]. A patch proposes more [3].\n\n## Conclusion\n\nDone [1].\n"


async def test_runner_writes_the_v2_fields_the_banner_and_the_yaml(tmp_path):
    res = await _run(tmp_path, GOOD, SMAP)
    q = res.quality
    assert res.status == RunStatus.COMPLETED
    assert q["citations_per_1k"] > 0 and q["uncited_facts"] == 0 and q["judge_unsupported"] is None
    assert q["stale_sources_count"] == 1 and q["stale_sources"][0]["n"] == 2 and q["weak_sources_count"] == 1 and q["weak_sources"][0]["n"] == 3
    assert q["max_prompt_tokens"] == 9000 and 0 < q["primary_share"] < 1
    assert "Sources older than the newest found: [2] dpdk.readthedocs.org 16.04 (newest 21.02); proposals / articles: [3]" in res.report_content
    assert '  citations_per_1k: ' in res.report_content and '  judge_unsupported: null' in res.report_content and '  stale_sources_count: 1' in res.report_content


async def test_runner_marks_a_run_without_citations_degraded(tmp_path):
    res = await _run(tmp_path, "# Ring\n\nThe ring is lockless and fast.\n\n## Conclusion\n\nDone.\n", SMAP, run_id="run_nocite")
    assert res.status == RunStatus.DEGRADED and res.quality["citations_per_1k"] == 0.0
    assert res.quality["degraded_reasons"] == ["no_citations"]


async def test_runner_without_a_source_map_is_not_degraded_for_missing_citations(tmp_path):
    res = await _run(tmp_path, "# Ring\n\nThe ring is lockless and fast.\n\n## Conclusion\n\nDone.\n", {}, run_id="run_nomap")
    assert res.status == RunStatus.COMPLETED and "degraded_reasons" not in res.quality


async def test_runner_on_a_trace_without_headers_prints_no_sources_line(tmp_path):
    plain = f"Source: {DPDK_OLD}\nTitle: t\nContent: {BODY}\n\nSource: {LWN}\nTitle: t\nContent: {BODY}\n"
    res = await _run(tmp_path, GOOD, {1: DPDK_NEW, 2: DPDK_OLD, 3: LWN}, context=plain, run_id="run_plain")
    assert res.quality["stale_sources"] == [] and res.quality["weak_sources"] == [] and "Sources older" not in res.report_content
