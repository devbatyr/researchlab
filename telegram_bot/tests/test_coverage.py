"""MP-31: aspects of a topic, the `## Coverage` table check, coverage_pct, the runner wiring."""

import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.config import Settings
from app.domain.coverage import check_coverage, find_section, parse_topic_aspects, strip_coverage
from app.domain.models import ResearchRequest, RunStatus
from app.services.aspects import model_aspects, pick_model, resolve_aspects
from app.services.runner import ResearchRunner

E1 = "DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers"
E2 = "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms"
E3 = "Raft consensus protocol: log replication, leader election and split-brain safety guarantees"
E4 = "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams"
E6 = "PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees"


@pytest.mark.parametrize("topic,want", [
    (E1, ["lock-free single/multi producer-consumer mechanics", "memory barriers"]),
    (E2, ["submission and completion queue ring buffers", "zero-copy mechanisms"]),  # E5 is the same topic as a detailed report
    (E3, ["log replication", "leader election", "split-brain safety guarantees"]),
    (E4, ["CR1/CR2 registers", "configuration bits", "timing diagrams"]),
    (E6, ["record format", "LSN", "checkpoints", "fsync durability guarantees"]),
    ("Linux futex basics: fast userspace mutex, wait and wake", ["fast userspace mutex", "wait", "wake"]),
])
def test_aspects_of_the_topics(topic, want):
    assert parse_topic_aspects(topic) == want


def test_delimiters_normalisation_and_duplicates():
    assert parse_topic_aspects("X: a; b / c and d") == ["a", "b", "c", "d"]  # `;`, ` / `, ` and ` without commas
    assert parse_topic_aspects("X: one and two, three") == ["one and two", "three"]  # with commas only the last item splits at `and`
    assert parse_topic_aspects("X: a, A , b,  c   d , and e") == ["a", "b", "c d", "e"]  # case-insensitive duplicates, spaces, a leading `and`
    assert parse_topic_aspects("X: ,, ;; --") == []
    assert parse_topic_aspects("") == [] and parse_topic_aspects("futex") == ["futex"]  # one aspect: the caller asks a model
    assert len(parse_topic_aspects("X: " + ", ".join(f"aspect{i}" for i in range(20)))) == 8
    assert parse_topic_aspects("Тема: ядро, сеть и диск") == ["ядро", "сеть", "диск"]


TABLE = """\
## Coverage

| Aspect | Status | Sources |
|---|---|---|
| Log replication | covered | [1][2] |
| Leader election | partial | [3] |
| Extra row | covered | [4] |

## Conclusion

Done.
"""
ASP = ["log replication", "leader election", "split-brain safety guarantees"]


def test_missing_aspect_is_appended_and_extra_rows_stay():
    out, info = check_coverage("# R\n\ntext\n\n" + TABLE, ASP)
    assert info["has_section"] and info["position"] == "before_conclusion"
    assert info["added"] == ["split-brain safety guarantees"] and info["extra"] == ["Extra row"]
    assert info["matched"] == {"log replication": "covered", "leader election": "partial", "split-brain safety guarantees": "not in sources"}
    assert "| split-brain safety guarantees (added by validator) | not in sources | — |" in out and "| Extra row | covered | [4] |" in out
    assert out.index("(added by validator)") < out.index("## Conclusion")  # the row sits in the table
    assert info["coverage_pct"] == round(100 * (1 + 0.5 + 0) / 3, 1) == 50.0


def test_all_present_nothing_is_added_and_pct_counts_partial_as_half():
    table = TABLE.replace("| Extra row | covered | [4] |", "| Split-brain safety guarantees | Partial | [5] |")
    out, info = check_coverage(table, ASP)
    assert out == table and info["added"] == [] and info["coverage_pct"] == 66.7  # (1 + 0.5 + 0.5) / 3


def test_fuzzy_match_by_words_one_row_one_aspect():
    table = ("## Coverage\n\n| Aspect | Status | Sources |\n|---|---|---|\n"
             "| Leader election and terms | covered | [1] |\n| Replication of the log | covered | [2] |\n| Safety | covered | [3] |\n\n## Conclusion\n")
    out, info = check_coverage(table, ASP)
    assert info["matched"]["leader election"] == "covered" and info["matched"]["log replication"] == "covered"
    assert info["added"] == ["split-brain safety guarantees"]  # `Safety` shares too few words with it
    one_row = "## Coverage\n\n| Aspect | Status | Sources |\n|---|---|---|\n| Log replication | covered | [1] |\n\n## Conclusion\n"
    _, info2 = check_coverage(one_row, ["log replication", "log replication details"])
    assert len(info2["added"]) == 1  # a row serves one aspect


def test_status_words_and_unknown_status():
    table = "## Coverage\n\n| Aspect | Status | Sources |\n|---|---|---|\n| a1 | Not in sources | - |\n| a2 | covered. | [1] |\n| a3 | maybe | [2] |\n\n## Conclusion\n"
    _, info = check_coverage(table, ["a1", "a2", "a3"])
    assert info["matched"] == {"a1": "not in sources", "a2": "covered", "a3": "unknown"} and info["unknown_status"] == ["a3"]
    assert info["coverage_pct"] == 33.3


def test_no_section_and_a_section_without_a_table():
    out, info = check_coverage("# R\n\ntext\n\n## Conclusion\n\nDone.\n", ASP)
    assert out.startswith("# R") and info["has_section"] is False and info["coverage_pct"] == 0.0 and info["added"] == []
    bare = "# R\n\n## Coverage\n\nAll aspects are covered.\n\n## Conclusion\n\nDone.\n"
    out2, info2 = check_coverage(bare, ASP)
    assert info2["has_section"] and info2["added"] == ASP and "| Aspect | Status | Sources |" in out2 and info2["coverage_pct"] == 0.0
    assert find_section(out2) is not None and out2.count("(added by validator)") == 3
    assert check_coverage("x", [])[1]["coverage_pct"] is None


def test_position_after_conclusion_and_strip_coverage():
    rep = "## Conclusion\n\nDone.\n\n" + TABLE.replace("## Conclusion\n\nDone.\n", "")
    assert check_coverage(rep, ASP)[1]["position"] == "after_conclusion"
    stripped = strip_coverage("# R\n\ntext\n\n" + TABLE)
    assert "Coverage" not in stripped and "Extra row" not in stripped and "## Conclusion" in stripped


# ---- aspects from a model ---------------------------------------------------------------------------------------------------------


async def _ollama(handler_chat, tags):
    app = web.Application()
    async def tags_handler(request):
        return web.json_response({"models": [{"name": n} for n in tags]})

    app.router.add_get("/api/tags", tags_handler)
    app.router.add_post("/api/chat", handler_chat)
    server = TestServer(app)
    await server.start_server()
    return server


def test_pick_model_prefers_fast_when_installed():
    assert pick_model(["gemma4:12b", "qwen3.5:9b"], "qwen3.5:9b", "gemma4:12b") == "qwen3.5:9b"
    assert pick_model(["gemma4:12b"], "qwen3.5:9b", "gemma4:12b") == "gemma4:12b"


async def test_model_is_asked_only_for_fewer_than_two_aspects_and_falls_back_to_smart():
    calls = []

    async def chat(request):
        body = await request.json()
        calls.append(body)
        return web.json_response({"message": {"content": json.dumps({"aspects": ["wait queues", "Wait queues", "priority inheritance", "", "requeue"]})}})

    server = await _ollama(chat, ["gemma4:12b"])
    url = f"http://{server.host}:{server.port}"
    try:
        assert await resolve_aspects(E3, url, "qwen3.5:9b", "gemma4:12b") == ["log replication", "leader election", "split-brain safety guarantees"]
        assert calls == []  # three aspects from the text: no model
        got = await resolve_aspects("futex", url, "qwen3.5:9b", "gemma4:12b")
    finally:
        await server.close()
    assert got == ["futex", "wait queues", "priority inheritance", "requeue"]
    assert calls[0]["model"] == "gemma4:12b" and calls[0]["think"] is False and calls[0]["options"]["num_predict"] == 300 and calls[0]["format"]["required"] == ["aspects"]


async def test_a_dead_model_server_gives_the_text_aspects_only():
    assert await model_aspects("futex", "http://127.0.0.1:9", "a", "b", timeout_s=2) == []
    assert await resolve_aspects("futex", "http://127.0.0.1:9", "a", "b", timeout_s=2) == ["futex"]


# ---- payload and runner -----------------------------------------------------------------------------------------------------


def test_payload_headers_carry_the_aspects():
    from app.domain.profiles import get_profile

    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query=E3, profile_id="systems")
    assert req.to_gptr_payload(get_profile("systems"), "english")["headers"]["aspects"] == ["log replication", "leader election", "split-brain safety guarantees"]
    one = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="futex")
    assert "aspects" not in one.to_gptr_payload(get_profile("systems"), "english")["headers"]


BODY = "x" * 200
CONTEXT = f"[1] Source: https://raft.github.io/raft.pdf | Tier: primary | Type: docs\nTitle: Raft\nContent: Log replication and leader election. {BODY}\n"
REPORT = ("# Raft\n\nLog replication copies entries [1]. Leader election uses terms [1].\n\n## Coverage\n\n| Aspect | Status | Sources |\n|---|---|---|\n"
          "| Log replication | covered | [1] |\n| Leader election | covered | [1] |\n\n## Conclusion\n\nDone [1].\n")


async def _run(tmp_path, report_text, run_id="run_cov"):
    report = tmp_path / "r.md"
    report.write_text(report_text, encoding="utf-8")
    trace = tmp_path / "t.json"
    trace.write_text(json.dumps({"events": [], "content": {"context": [CONTEXT], "source_map": {"1": "https://raft.github.io/raft.pdf"}}}), encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            return {"md": str(report), "json": str(trace)}

    runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20), gptr_client=MockGPTRClient())
    req = ResearchRequest(user_id=46, chat_id=46, status_msg_id=46, query=E3, run_id=run_id, profile_id="systems", report_type="research_report")

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)
    return res, req


async def test_runner_adds_the_missing_row_and_writes_coverage_pct(tmp_path):
    res, req = await _run(tmp_path, REPORT)
    assert req.aspects == ["log replication", "leader election", "split-brain safety guarantees"]
    q = res.quality
    assert res.status == RunStatus.COMPLETED and q["aspects"] == req.aspects and q["coverage_pct"] == 66.7
    assert q["coverage"]["added"] == ["split-brain safety guarantees"] and q["coverage"]["position"] == "before_conclusion"
    assert "| split-brain safety guarantees (added by validator) | not in sources | — |" in res.report_content
    assert "  coverage_pct: 66.7" in res.report_content and "split-brain safety guarantees (added by validator)" in res.report_content
    assert "not found in the collected sources" not in res.report_content or "split-brain" not in res.report_content.split("Fact check")[1][:400]  # the table is not read by the fact check


async def test_runner_without_a_coverage_section_is_degraded_not_failed(tmp_path):
    res, _ = await _run(tmp_path, REPORT.split("## Coverage")[0] + "## Conclusion\n\nDone [1].\n", "run_nocov")
    assert res.success and res.status == RunStatus.DEGRADED
    assert "no_coverage" in res.quality["degraded_reasons"] and res.quality["coverage_pct"] == 0.0 and res.quality["coverage"]["has_section"] is False
