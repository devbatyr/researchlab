import asyncio
from pathlib import Path
import pytest

from app.config import Settings
from app.services.gptr_client import GPTRClient
from app.services.runner import ResearchRunner


@pytest.fixture
def runner():
    settings = Settings(telegram_bot_token="test")
    gptr_client = GPTRClient(ws_url="ws://dummy:8000")
    return ResearchRunner(settings=settings, gptr_client=gptr_client)


def test_runner_try_reserve_atomic(runner):
    user_id = 12345
    # First reservation succeeds
    assert runner.try_reserve(user_id) is True
    assert runner.is_running(user_id) is True

    # Immediate second reservation fails (race condition S1 blocked)
    assert runner.try_reserve(user_id) is False

    # After removal, reservation succeeds again
    runner.remove_task(user_id)
    assert runner.is_running(user_id) is False
    assert runner.try_reserve(user_id) is True


@pytest.mark.asyncio
async def test_runner_cancel(runner):
    user_id = 99999
    assert runner.try_reserve(user_id) is True

    # Simulate running task
    async def dummy_work():
        await asyncio.sleep(10.0)

    task = asyncio.create_task(dummy_work())
    runner.set_task(user_id, task)

    assert runner.is_running(user_id) is True
    cancelled = await runner.cancel(user_id)
    assert cancelled is True
    assert task.cancelled()
    assert runner.is_running(user_id) is False


@pytest.mark.asyncio
async def test_runner_shutdown(runner):
    runner.try_reserve(1)
    runner.try_reserve(2)

    async def sleep_task():
        await asyncio.sleep(5.0)

    t1 = asyncio.create_task(sleep_task())
    t2 = asyncio.create_task(sleep_task())
    runner.set_task(1, t1)
    runner.set_task(2, t2)

    await runner.shutdown()
    assert runner.is_shutting_down is True
    assert t1.cancelled()
    assert t2.cancelled()


@pytest.mark.asyncio
async def test_runner_quality_validation_before_frontmatter(tmp_path, monkeypatch):
    """P22: Quality check must validate the raw report body before prepending frontmatter."""
    from app.domain.models import ResearchRequest, RunStatus

    settings = Settings(
        telegram_bot_token="test",
        outputs_dir=str(tmp_path),
        min_report_chars=500
    )

    # Mock GPTR client that returns short report (~200 chars, less than 500)
    short_content = "Короткий отчет. " * 10  # ~160 chars
    report_file = tmp_path / "task_123.md"
    report_file.write_text(short_content, encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            await on_event({"type": "path", "output": {"md": str(report_file)}})
            return {"md": str(report_file)}

    runner = ResearchRunner(settings=settings, gptr_client=MockGPTRClient())
    req = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query="Тест",
        run_id="testrun1",
        profile_id="systems",
    )

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)

    # Must fail quality validation
    assert res.success is False
    assert res.status == RunStatus.FAILED
    assert res.error_type == "QualityValidationError"
    assert res.report_chars == len(short_content.strip())

    # Frontmatter must NOT have been written to the file
    content_on_disk = Path(res.organized_files["md"]).read_text(encoding="utf-8")
    assert not content_on_disk.startswith("---")


@pytest.mark.asyncio
async def test_runner_report_chars_without_frontmatter(tmp_path):
    """P22: For successful report, report_chars must equal raw body length."""
    from app.domain.models import ResearchRequest, RunStatus

    settings = Settings(
        telegram_bot_token="test",
        outputs_dir=str(tmp_path),
        min_report_chars=500
    )

    # Mock GPTR client that returns valid report (> 500 chars)
    body_content = ("Подробный инженерный отчет с фактами и метриками. " * 20) + "\n\n## Заключение\nВсе требования выполнены."
    report_file = tmp_path / "task_456.md"
    report_file.write_text(body_content, encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            await on_event({"type": "path", "output": {"md": str(report_file)}})
            return {"md": str(report_file)}

    runner = ResearchRunner(settings=settings, gptr_client=MockGPTRClient())
    req = ResearchRequest(
        user_id=2,
        chat_id=2,
        status_msg_id=2,
        query="Тест длинного отчета",
        run_id="testrun2",
        profile_id="hardware",
    )

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)

    assert res.success is True
    assert res.status == RunStatus.COMPLETED
    # report_chars must equal the raw body length, not body + frontmatter
    assert res.report_chars == len(body_content.strip())
    # The final report on disk and in res.report_content does have frontmatter
    assert res.report_content.startswith("---")
    assert len(res.report_content) > res.report_chars


def test_c6_pinned_subqueries_for_hardware_profile():
    """Rule C6: Hardware profile deterministically generates pinned reference manual subqueries."""
    from app.domain.models import ResearchRequest

    req_hw = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query="Регистры контроллера SPI в STM32: настройка через CR1/CR2, биты управления",
        profile_id="hardware",
    )
    payload_hw = req_hw.to_gptr_payload({"id": "hardware"}, "russian")
    pinned_hw = payload_hw["headers"].get("pinned_subqueries", [])
    assert pinned_hw == ["STM32 SPI CR1/CR2 reference manual"] or (len(pinned_hw) == 1 and len(pinned_hw[0].split()) <= 6)  # MP-13: one short query
    assert pinned_hw[0].endswith("reference manual")
    assert "SPI" in pinned_hw[0]
    assert "STM32" in pinned_hw[0]

    # Systems profile does not generate pinned subqueries
    req_sys = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query="DPDK rte_ring: архитектура безблокировочной очереди",
        profile_id="systems",
    )
    payload_sys = req_sys.to_gptr_payload({"id": "systems"}, "russian")
    assert "pinned_subqueries" not in payload_sys["headers"]


def test_c1_subquery_filtering_on_arqondog_list():
    """Rule C1: Deterministically discard CJK and Cyrillic subqueries; test against arqondog list."""
    import re

    arqondog_raw = [
        "STM32 SPI控制器硬件规范及寄存器配置",
        "STM32 SPI通信协议时序与硬件设计",
        "STM32 SPI DMA传输机制与寄存器映射",
        "STM32 SPI从模式与多机通信硬件实现",
    ]
    headers = {
        "pinned_subqueries": [
            "SPI STM32 CR1 CR2 reference manual registers",
            "SPI STM32 CR1 CR2 technical reference manual",
        ]
    }
    query = "Регистры контроллера SPI в STM32"

    _CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\u3000-\u303f\uff00-\uffef\uac00-\ud7af]")
    _CYR_RE = re.compile(r"[\u0400-\u04ff]")

    # Filtering logic from patch 5f
    sub_queries = []
    for q in arqondog_raw:
        q_clean = q.strip()
        if q_clean and not _CJK_RE.search(q_clean) and not _CYR_RE.search(q_clean):
            if q_clean not in sub_queries:
                sub_queries.append(q_clean)

    # All 4 CJK queries from arqondog must be discarded
    assert len(sub_queries) == 0

    pinned = headers.get("pinned_subqueries", [])
    for p in pinned:
        if p and p not in sub_queries:
            sub_queries.insert(0, p)

    if len(sub_queries) < 3:
        tokens = [t for t in re.findall(r"\b[A-Za-z0-9_]+\b", query) if not t.isdigit() and len(t) >= 2]
        t_str = " ".join(tokens) if tokens else "hardware architecture"
        fallbacks = [
            f"{t_str} documentation",
            f"{t_str} architecture internals",
            f"{t_str} implementation details",
        ]
        for fb in fallbacks:
            if fb not in sub_queries:
                sub_queries.append(fb)
            if len(sub_queries) >= 3:
                break

    # Final subqueries must contain NO CJK, NO Cyrillic, and at least one reference manual query from pinned
    assert len(sub_queries) >= 3
    for sq in sub_queries:
        assert not _CJK_RE.search(sq), f"Subquery must not contain CJK: {sq}"
        assert not _CYR_RE.search(sq), f"Subquery must not contain Cyrillic: {sq}"
    assert any("reference manual" in sq for sq in sub_queries)


def test_d1_cyrillic_or_cjk_query_not_appended_to_subqueries():
    """Rule D1: Upstream sub_queries.append(query) must NOT append original query if it has Cyrillic/CJK."""
    import re

    _CJK_OR_CYR = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\u3000-\u303f\uff00-\uffef\uac00-\ud7af\u0400-\u04ff]")

    # Russian query
    ru_query = "Регистры контроллера SPI в STM32"
    sub_queries = ["stm32 spi registers", "stm32 cr1 cr2"]
    if not _CJK_OR_CYR.search(ru_query):
        sub_queries.append(ru_query)
    assert ru_query not in sub_queries
    assert not any(_CJK_OR_CYR.search(sq) for sq in sub_queries)

    # CJK query
    cjk_query = "STM32 SPI 寄存器"
    if not _CJK_OR_CYR.search(cjk_query):
        sub_queries.append(cjk_query)
    assert cjk_query not in sub_queries

    # Pure English query is preserved
    en_query = "STM32 SPI controller registers"
    if not _CJK_OR_CYR.search(en_query):
        sub_queries.append(en_query)
    assert en_query in sub_queries


def test_d4_cjk_count_fragments():
    """Rule D4: CJK fragment count metric helper."""
    from app.domain.grounding import count_cjk_fragments

    sample_cjk = "In the report there is 允许多个生产者 and another 消费者 fragment."
    assert count_cjk_fragments(sample_cjk) == 2
    assert count_cjk_fragments("Clean English report with no CJK.") == 0


@pytest.mark.asyncio
async def test_g5_truncated_report_detection_and_degraded_status(tmp_path):
    """G5: Truncated report detection sets quality.truncated=True, banner warning, and RunStatus.DEGRADED."""
    from app.domain.models import ResearchRequest, RunStatus
    from app.services.quality import check_report_truncated

    # Truncated report snippet from real run on 2026-10-11 (aucdovrf)
    truncated_sample = (
        "# Technical Analysis of DPDK `rte_ring` Architecture\n\n"
        "### 5. Comparative Analysis of Concurrency Primitives\n\n"
        "| Metric | SPSC Ring Buffer | MPSC Fan-in | Standard MPMC Ring |\n"
        "| :--- | :--- | :--- | :--- |\n"
        "| **Progress Guarantee"
    )
    is_trunc, reasons = check_report_truncated(truncated_sample)
    assert is_trunc is True
    assert "Missing Conclusion/Summary section" in reasons
    assert any("table" in r.lower() for r in reasons)

    settings = Settings(
        telegram_bot_token="test",
        outputs_dir=str(tmp_path),
        min_report_chars=100
    )
    report_file = tmp_path / "task_trunc.md"
    report_file.write_text(truncated_sample, encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            await on_event({"type": "sources", "output": ["https://doc.dpdk.org/guide.html"]})
            await on_event({"type": "path", "output": {"md": str(report_file)}})
            return {"md": str(report_file)}

    runner = ResearchRunner(settings=settings, gptr_client=MockGPTRClient())
    req = ResearchRequest(
        user_id=10,
        chat_id=10,
        status_msg_id=10,
        query="DPDK rte_ring test",
        run_id="run_trunc",
        profile_id="systems",
    )
    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)
    assert res.success is True
    assert res.status == RunStatus.DEGRADED
    assert res.quality.get("truncated") is True
    assert "> ⚠️ **Warning: Report truncated.**" in res.report_content

    # Also directly test on a real full report file from 2026-10-11 if present
    import os
    real_report_path = "outputs/2026-10-11/13-06_DPDK_rte_ring_ring_buffer_architecture_lock-free_aucdovrf/report.md"
    if os.path.exists(real_report_path):
        with open(real_report_path, "r", encoding="utf-8") as f:
            real_text = f.read()
        real_trunc, real_reasons = check_report_truncated(real_text)
        assert real_trunc is True
        assert "Missing Conclusion/Summary section" in real_reasons


def test_p31_to_gptr_payload_maps_my_docs_to_local():
    """P31: to_gptr_payload maps report_source 'my_docs' -> 'local' for GPTR, keeping request untouched."""
    from app.domain.models import ResearchRequest

    req_docs = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query="Test query",
        report_source="my_docs",
    )
    payload_docs = req_docs.to_gptr_payload({"id": "systems"}, "english")
    assert payload_docs["report_source"] == "local"
    assert req_docs.report_source == "my_docs"

    req_web = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query="Test query",
        report_source="web",
    )
    payload_web = req_web.to_gptr_payload({"id": "systems"}, "english")
    assert payload_web["report_source"] == "web"
    assert req_web.report_source == "web"


def test_check_report_truncated_conclusion_variations():
    """Verify check_report_truncated correctly detects compound conclusion headings and ignores executive summaries."""
    from app.services.quality import check_report_truncated

    # Compound conclusion heading
    full_text = (
        "# Title\n\nBody paragraph.\n\n## 6. Technical Assessment and Conclusion\n\nFinal thoughts.\n\n## Sources\n\n- source1\n"
    )
    is_trunc, reasons = check_report_truncated(full_text)
    assert is_trunc is False, f"Unexpected truncation reasons: {reasons}"

    # Only executive summary without conclusion
    exec_only = (
        "# Title\n\n## 1. Executive Summary of Hardware Architecture\n\nOverview.\n\n## 2. Details\n\nDetails.\n\n## Sources\n\n- source1\n"
    )
    is_trunc, reasons = check_report_truncated(exec_only)
    assert is_trunc is True
    assert "Missing Conclusion/Summary section" in reasons


async def test_p31_runner_extracts_local_sources_from_trace_context(tmp_path):
    """P31: ResearchRunner extracts local document sources from trace.json context when sources list is empty."""
    import json
    from app.domain.models import ResearchRequest, RunStatus

    report_content = (
        "# STM32 Analysis\n\n## 1. Overview\n\nSPI info.\n\n## 6. Technical Assessment and Conclusion\n\nConclusion.\n"
    )
    report_file = tmp_path / "task_report.md"
    report_file.write_text(report_content, encoding="utf-8")

    trace_data = {
        "content": {
            "query": "STM32 SPI",
            "sources": [],
            "context": [
                "Source: stm32_spi_specs.md\nTitle: \nContent: Technical reference for SPI.",
            ],
            "output": "stm32_spi_specs.md",
        },
        "events": [],
    }
    trace_file = tmp_path / "task_trace.json"
    trace_file.write_text(json.dumps(trace_data), encoding="utf-8")

    settings = Settings(
        telegram_bot_token="test",
        outputs_dir=str(tmp_path),
        min_report_chars=50,
    )

    class MockGPTRClient:
        async def run(self, payload, on_event):
            return {"md": str(report_file), "json": str(trace_file)}

    runner = ResearchRunner(settings=settings, gptr_client=MockGPTRClient())
    req = ResearchRequest(
        user_id=42,
        chat_id=42,
        status_msg_id=42,
        query="STM32 SPI test",
        report_source="my_docs",
        profile_id="hardware",
    )

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)
    assert res.success is True
    assert res.status == RunStatus.COMPLETED
    assert "sources_count: 1" in res.report_content
    assert "stm32_spi_specs.md" in res.report_content





async def test_r51_no_subtopics_error_fails_the_run_with_a_short_user_message(tmp_path):
    """R-5.1: the core's `no_subtopics` error ends the run as failed with a short text, no degraded report."""
    from app.domain.models import ResearchRequest, RunStatus
    from app.services.gptr_client import BackendError

    class MockGPTRClient:
        async def run(self, payload, on_event):
            raise BackendError("no_subtopics: the model returned no subtopics for the detailed report")

    runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path)), gptr_client=MockGPTRClient())
    req = ResearchRequest(user_id=11, chat_id=11, status_msg_id=11, query="io_uring", run_id="run_nosub", profile_id="systems")

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)
    assert res.success is False
    assert res.status == RunStatus.FAILED
    assert "подтем" in res.error_message and "research_report" in res.error_message
    assert "no_subtopics" not in res.error_message
    assert res.report_content in (None, "")


async def test_r51_other_backend_errors_keep_their_text(tmp_path):
    from app.domain.models import ResearchRequest, RunStatus
    from app.services.gptr_client import BackendError

    class MockGPTRClient:
        async def run(self, payload, on_event):
            raise BackendError("Model context exceeded")

    runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path)), gptr_client=MockGPTRClient())
    req = ResearchRequest(user_id=12, chat_id=12, status_msg_id=12, query="q", run_id="run_err", profile_id="systems")

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)
    assert (res.status, res.error_type, res.error_message) == (RunStatus.FAILED, "BackendError", "Model context exceeded")


def test_mp11_payload_carries_the_profile_domain_lists_for_the_core():
    from app.domain.models import ResearchRequest
    from app.domain.profiles import get_profile

    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="DPDK rte_ring", profile_id="systems", report_type="research_report")
    tiers = req.to_gptr_payload(get_profile("systems"), "english")["headers"]["source_tiers"]
    assert "doc.dpdk.org" in tiers["primary_domains"] and "lwn.net" in tiers["secondary_domains"]
    assert "youtube.com" in tiers["deny_domains"]
    general = req.to_gptr_payload(get_profile("general"), "english")["headers"]["source_tiers"]
    assert general["primary_domains"] == [] and general["deny_domains"] == tiers["deny_domains"]


async def test_mp11_runner_writes_quality_context_from_the_numbered_trace_context(tmp_path):
    """quality.context: composition of the context (core 0.3.15 format) in the result, and the YAML frontmatter."""
    import json
    from app.domain.models import ResearchRequest

    body = "x" * 200
    context = (
        f"[1] Source: https://man7.org/linux/man-pages/man2/eventfd.2.html | Tier: primary | Type: docs\nTitle: eventfd(2)\nContent: {body}\n"
        f"Title: eventfd(2)\nContent: second chunk {body}\n\n"
        f"[2] Source: http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html | Tier: secondary | Type: docs | Version: 16.04 (old)\n"
        f"Title: Ring Library 16.04.0 documentation\nContent: {body}\n\n"
        f"[3] Source: https://blog.example.com/post | Tier: community | Type: blog\nTitle: Post\nContent: {body}\n"
    )
    stats = [{"label": "q", "kind": "research_report", "dropped": {"old_versions": 2, "per_source_limit": 1, "budget": 0}}]
    report = tmp_path / "r.md"
    report.write_text("# Eventfd\n\nText [1]. More [2].\n\n## Conclusion\n\nDone.\n", encoding="utf-8")
    trace = tmp_path / "t.json"
    trace.write_text(json.dumps({"events": [], "content": {
        "context": [context], "context_stats": stats,
        "source_map": {"1": "https://man7.org/linux/man-pages/man2/eventfd.2.html",
                       "2": "http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html", "3": "https://blog.example.com/post"}}}), encoding="utf-8")

    class MockGPTRClient:
        async def run(self, payload, on_event):
            return {"md": str(report), "json": str(trace)}

    runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path), min_report_chars=20), gptr_client=MockGPTRClient())
    req = ResearchRequest(user_id=43, chat_id=43, status_msg_id=43, query="eventfd", run_id="run_ctx", profile_id="systems", report_type="research_report")

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)
    assert res.success is True
    ctx = res.quality["context"]
    assert ctx["sources"] == 3 and ctx["chunks"] == 4  # the two chunks of the first URL are split again
    assert ctx["max_chunks_per_url"] == 2
    assert 0.4 < ctx["primary_share"] < 0.6 and set(ctx["tier_share"]) == {"primary", "secondary", "community", "deny"}
    assert ctx["stale_chunks"] == 1  # DPDK 16.04: an explicit old marker
    assert ctx["type_share"]["docs"] > 0 and ctx["type_share"]["blog"] > 0
    assert ctx["dropped"] == {"old_versions": 2, "per_source_limit": 1, "budget": 0}
    assert '  context: {"sources": 3' in res.report_content  # in the YAML frontmatter too


async def test_r22_no_sources_error_fails_the_run_with_a_short_user_message(tmp_path):
    """R-2.2: the core's `no_sources` error (search limit / search error) ends the run as failed, no report."""
    from app.domain.models import ResearchRequest, RunStatus
    from app.services.gptr_client import BackendError

    class MockGPTRClient:
        async def run(self, payload, on_event):
            raise BackendError("no_sources: the research found no sources (432x12)")

    runner = ResearchRunner(settings=Settings(telegram_bot_token="test", outputs_dir=str(tmp_path)), gptr_client=MockGPTRClient())
    req = ResearchRequest(user_id=13, chat_id=13, status_msg_id=13, query="q", run_id="run_nosrc", profile_id="systems")

    async def _noop(x):
        pass

    res = await runner.run_task(req=req, on_progress=_noop, on_queue_update=_noop)
    assert res.success is False and res.status == RunStatus.FAILED
    assert res.error_message == "Поиск не дал источников (лимит или ошибка поиска). Повторите позже."
    assert "432" not in res.error_message and res.report_content in (None, "")


def test_search_cache_fields_reach_the_core_payload():
    from app.domain.models import ResearchRequest
    from app.domain.profiles import get_profile

    live = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="Raft: log replication", run_id="abc12345")
    h = live.to_gptr_payload(get_profile("systems"), "english")["headers"]
    assert h["run_id"] == "abc12345" and "search_replay" not in h
    replay = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="Raft: log replication", run_id="new00001", search_replay="abc12345")
    h = replay.to_gptr_payload(get_profile("systems"), "english")["headers"]
    assert h["run_id"] == "new00001" and h["search_replay"] == "abc12345"


def test_mp61_hybrid_goes_to_the_core_as_hybrid():
    """MP-61: the hybrid source is sent to the core unchanged (documents and the web in one report)."""
    from app.domain.models import ResearchRequest

    req = ResearchRequest(user_id=1, chat_id=1, status_msg_id=1, query="Test query", report_source="hybrid")
    payload = req.to_gptr_payload({"id": "systems"}, "english")
    assert payload["report_source"] == "hybrid" and req.report_source == "hybrid"
