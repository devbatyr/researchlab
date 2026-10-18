#!/usr/bin/env python3
"""
CLI tool for running autonomous research tasks using the ResearchRunner service.
"""

import argparse
import asyncio
import dataclasses
import json
import os
import re
import sys
from pathlib import Path

# Add telegram_bot and root directory to python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, "/app")
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "telegram_bot"))

from app.config import get_settings  # noqa: E402
from app.domain.grounding import count_cjk_fragments  # noqa: E402
from app.domain.models import ProgressSnapshot, ResearchRequest, Stage  # noqa: E402
from app.services.gptr_client import GPTRClient  # noqa: E402
from app.services.runner import ResearchRunner  # noqa: E402
from app.services.store import StoreService  # noqa: E402


def parse_args():
    parser = argparse.ArgumentParser(description="Run autonomous research task via ResearchRunner.")
    parser.add_argument("query", nargs="?", default="", help="Research topic")
    parser.add_argument("--query", "-q", dest="query_opt", default="", help="Research topic (flag)")
    parser.add_argument("--profile", "-p", default="systems", help="Profile (systems, hardware, etc.)")
    parser.add_argument("--mode", "-m", default="research_report", help="Report type (research_report, detailed_report, outline_report)")
    parser.add_argument("--tone", "-t", default="Objective", help="Tone (Objective, Analytical, etc.)")
    parser.add_argument("--replay", default="", help="SEARCH_CACHE=replay: run_id of the recording in outputs/search_cache/ to replay")
    parser.add_argument("--deepen-of", default="", metavar="RUN_ID",
                        help="MP-50: a deepening run of RUN_ID on --aspect (the parent's snapshot is the document; source hybrid)")
    parser.add_argument("--aspect", default="", help="MP-50: the aspect to deepen (with --deepen-of)")
    parser.add_argument("--repeat-of", default="", metavar="RUN_ID",
                        help="MP-43: a second run of the same topic and settings as RUN_ID (its settings come from the store); the fact sheets are compared")
    parser.add_argument("--report-source", default="web", choices=["web", "local", "hybrid"],
                        help="Where the report takes its sources: web (Tavily), local (my-docs), hybrid (documents first, then the web)")
    parser.add_argument("--label", "-l", default="", help="Model label for tracking (e.g. qwen3:14b)")
    return parser.parse_args()


async def run_cli() -> None:
    args = parse_args()
    query = (args.query_opt or args.query).strip()
    if not query and not (args.deepen_of or args.repeat_of):  # --deepen-of / --repeat-of take the topic from the store
        print("Usage: ./scripts/cli_research.py \"Topic\" [--profile hardware] [--mode research_report] [--tone Objective] [--label qwen3:14b]")
        sys.exit(1)

    profile_id = args.profile
    report_type = args.mode
    tone = args.tone
    label = args.label
    report_source = args.report_source

    settings = get_settings()
    ws_override = os.environ.get("GPTR_WS_URL")
    if ws_override:
        settings.gptr_ws_url = ws_override

    if label:
        settings.smart_llm_model = label
        settings.strategic_llm_model = label

    # Ensure outputs directory on host
    if not os.path.exists(settings.outputs_dir) and not settings.outputs_dir.startswith("/app"):
        pass
    else:
        if settings.outputs_dir == "/app/outputs" and not os.path.exists("/app/outputs"):
            settings.outputs_dir = str(ROOT_DIR / "outputs")

    db_url = os.environ.get("DATABASE_URL")
    store = StoreService(db_url) if db_url else None

    if args.deepen_of:  # MP-50: the settings of the parent, the aspect as the topic's aspect, the parent's snapshot as the document
        if store is None or not args.aspect:
            print("--deepen-of needs DATABASE_URL and --aspect")
            sys.exit(1)
        parent = await store.get_run(args.deepen_of)
        if parent is None:
            print(f"No run {args.deepen_of} in the store")
            sys.exit(1)
        from app.domain.deepen import child_query
        query = child_query(str(parent.request.get("query") or ""), args.aspect)
        profile_id = str(parent.request.get("profile_id") or profile_id)
        tone = str(parent.request.get("tone") or tone)
        report_type = "research_report"
        report_source = "hybrid"
        print(f"🔎 Углубление {args.deepen_of} по аспекту: {args.aspect}")
    if args.repeat_of:  # MP-43: the settings of the first run, from the store
        if store is None:
            print("--repeat-of needs DATABASE_URL (the settings of the first run are in the store)")
            sys.exit(1)
        first = await store.get_run(args.repeat_of)
        if first is None:
            print(f"No run {args.repeat_of} in the store")
            sys.exit(1)
        query = str(first.request.get("query") or query)
        profile_id = str(first.request.get("profile_id") or profile_id)
        report_type = str(first.request.get("report_type") or report_type)
        tone = str(first.request.get("tone") or tone)
        report_source = str(first.request.get("report_source") or report_source)
        print(f"🔁 Повтор прогона {args.repeat_of}: тема, профиль, тон, режим и источник из базы")

    print(f"🚀 Запуск исследования:")
    print(f"📌 Тема: {query}")
    print(f"🎯 Профиль: {profile_id}")
    print(f"🎭 Тон: {tone}")
    print(f"📊 Режим: {report_type}")
    print(f"🏷️ Модель (метка): {label or settings.smart_llm_model}")
    print(f"🌐 WebSocket URL: {settings.gptr_ws_url}")
    print(f"📁 Папка сохранения: {settings.outputs_dir}\n")

    gptr_client = GPTRClient(
        ws_url=settings.gptr_ws_url,
        idle_timeout_s=settings.run_idle_timeout_s,
        total_timeout_s=settings.run_total_timeout_s,
        max_size_mb=settings.ws_max_size_mb
    )

    runner = ResearchRunner(settings=settings, gptr_client=gptr_client)

    from datetime import datetime
    from app.domain.models import RunRecord, RunStatus, generate_run_id

    run_id = generate_run_id()
    req = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query=query,
        profile_id=profile_id,
        report_type=report_type,
        tone=tone,
        report_source=report_source,
        run_id=run_id,
        search_replay=args.replay or None,
        repeat_of=args.repeat_of or None,
        parent_run_id=args.deepen_of or None,
    )

    print(f"🆔 run_id: {run_id}")

    if store:
        try:
            run_rec = RunRecord(
                run_id=run_id,
                user_id=req.user_id,
                chat_id=req.chat_id,
                status_msg_id=req.status_msg_id,
                request=dataclasses.asdict(req),
                status=RunStatus.RUNNING,
                stage=Stage.IDLE,
                created_at=datetime.utcnow(),
                started_at=datetime.utcnow(),
            )
            await store.create_run(run_rec)
        except Exception as e:
            print(f"Warning: Failed to create run in store: {e}")

    async def on_progress(snapshot: ProgressSnapshot) -> None:
        stage_name = snapshot.stage.name
        log_text = (snapshot.last_log or "").strip().replace("\n", " ")
        if len(log_text) > 100:
            log_text = log_text[:97] + "..."
        if log_text:
            print(f"[{stage_name}] {log_text}")

    result = await runner.run_task(req=req, on_progress=on_progress)
    consistency = (result.quality or {}).get("consistency") if result.quality else None
    if consistency:  # MP-43: the discrepancies of the two fact sheets
        if consistency.get("error"):
            print(f"🔁 Сравнение с прогоном {args.repeat_of}: {consistency['error']}")
        else:
            from app.domain.consistency import message_lines
            print("\n".join(message_lines(consistency)))

    report_path = result.organized_files.get("md", "")
    trace_path = result.organized_files.get("json", "")

    # Subqueries and C1 dropped
    trace_subqueries = []
    trace_sources = []
    c1_dropped = 0
    if trace_path and os.path.exists(trace_path):
        try:
            with open(trace_path, "r", encoding="utf-8") as f:
                tdata = json.load(f)
            trace_content = tdata.get("content", {})
            trace_subqueries = trace_content.get("subqueries", [])
            trace_sources = trace_content.get("sources", [])
            c1_dropped = trace_content.get("c1_dropped_subqueries", 0)
            if not trace_subqueries:
                for ev in tdata.get("events", []):
                    d = ev.get("data", {})
                    if d.get("key") == "subqueries" and isinstance(d.get("output"), list):
                        trace_subqueries = d["output"]
            if not trace_sources:
                for ev in tdata.get("events", []):
                    d = ev.get("data", {})
                    if d.get("key") == "sources" and isinstance(d.get("output"), list):
                        trace_sources = d["output"]
        except Exception as e:
            print(f"Error reading trace: {e}")

    if store:
        try:
            await store.update_run(
                run_id=run_id,
                status=result.status.value if result.success else RunStatus.FAILED.value,
                stage=Stage.COMPLETED.value if result.success else Stage.IDLE.value,
                finished_at=datetime.utcnow(),
                sources=list(trace_sources),
                report_chars=len(result.report_content.strip()),
                artifacts=result.organized_files,
                quality=result.quality or {"grounding": result.grounding},
                error=result.error_message,
            )
        except Exception as e:
            print(f"Warning: Failed to update run in store: {e}")

    if result.success:
        # Extract metrics
        report_text = result.report_content or ""
        chars_count = len(report_text.strip())
        duration_s = result.duration_s

        has_ref_manual = any("reference manual" in sq.lower() for sq in trace_subqueries)
        cjk_count = count_cjk_fragments(report_text)

        # Non-latin characters outside code and links
        text_without_code = re.sub(r"```.*?```", "", report_text, flags=re.DOTALL)
        text_without_code = re.sub(r"`.*?`", "", text_without_code)
        text_without_links = re.sub(r"https?://\S+", "", text_without_code)
        non_latin_chars = re.findall(r"[^\x00-\x7F\s]", text_without_links)
        non_latin_count = len(non_latin_chars)

        # Reasoning traces
        has_thinking = bool(re.search(r"<(?:think|thought)>|Okay, let me|Let me analyze", report_text, re.IGNORECASE))

        # Grounding metrics
        grounding = result.grounding or {}
        grounding_rate = grounding.get("rate")
        ungrounded_facts = grounding.get("ungrounded_facts", [])

        # Sources section and links
        has_sources_sec = bool(re.search(r"(?im)^(?:#{1,6}\s+|\*{2}\s*)(?:Sources|References|Bibliography|Источники|Ссылки)", report_text))
        has_inline_links = bool(re.search(r"\[.*?\]\(https?://.*?\)", report_text))

        domains = set()
        for src in trace_sources:
            m = re.search(r"https?://(?:www\.)?([^/]+)", src)
            if m:
                domains.add(m.group(1))

        print("\n" + "=" * 60)
        if result.status == RunStatus.DEGRADED:
            print("⚠️ Исследование завершено с ПРЕДУПРЕЖДЕНИЕМ (отчёт обрезан, статус: degraded)!")
            trunc_reasons = (result.quality or {}).get("truncation_reasons", [])
            if trunc_reasons:
                print(f"   Причины обрыва: {', '.join(trunc_reasons)}")
        else:
            print("✅ Исследование успешно завершено!")
        print(f"⏱️ Длительность: {duration_s:.1f} с ({duration_s / 60:.1f} мин)")
        print(f"📄 Длина отчёта: {chars_count} символов")
        print(f"🔍 Подзапросы ({len(trace_subqueries)}): {trace_subqueries}")
        print(f"   • Отброшено C1: {c1_dropped}")
        print(f"   • Reference manual в подзапросах: {has_ref_manual}")
        print(f"🌐 Домены источников ({len(domains)}): {', '.join(sorted(domains)[:10])}")
        print(f"🈲 CJK фрагментов: {cjk_count}")
        print(f"🔤 Не латиница вне кода/ссылок: {non_latin_count}")
        print(f"🧠 Остатки рассуждений: {'Да' if has_thinking else 'Нет'}")
        print(f"🛡️ Валидатор: rate={grounding_rate}, ungrounded={len(ungrounded_facts)} ({ungrounded_facts[:5]})")
        print(f"📚 Раздел источников: {'Есть' if has_sources_sec else 'Нет'}, ссылок: {'Есть' if has_inline_links else 'Нет'}")
        print(f"📁 Путь к отчёту: {report_path}")
        print("=" * 60)
    else:
        print("\n" + "=" * 60)
        print(f"❌ Ошибка исследования ({result.error_type}):")
        print(f"{result.error_message}")
        print("=" * 60)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_cli())
