#!/usr/bin/env python3
"""Stage 5 Final Round Verification Script (C1, C6, C2, C4, C5, C7).

Runs 2 research runs for each of the 3 canonical topics:
1. STM32 SPI (Hardware / Objective)
2. ESP32 I2C (Hardware / Objective)
3. DPDK rte_ring (Systems / Objective)

Collects and reports:
- Язык подзапросов (C1)
- Наличие подзапроса с 'reference manual' (C6)
- Домены источников
- CJK до и после перевода (C2)
- Помеченные ungrounded факты (C4, C5)
- Единственность раздела источников (C4)
"""

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

# Ensure telegram_bot is in sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
if (ROOT_DIR / "telegram_bot").exists():
    sys.path.insert(0, str(ROOT_DIR / "telegram_bot"))
if Path("/app").exists():
    sys.path.insert(0, "/app")

from app.config import get_settings
from app.domain.grounding import count_cjk_fragments, strip_grounding_annotations
from app.domain.models import ProgressSnapshot, ResearchRequest, RunRecord, RunStatus, Stage, generate_run_id
from app.services.gptr_client import GPTRClient
from app.services.runner import ResearchRunner
from app.services.store import StoreService

TASKS = [
    # 1. STM32 SPI
    {
        "id": "stm32_1",
        "name": "STM32 SPI [1/2]",
        "topic": "STM32 SPI",
        "profile": "hardware",
        "tone": "Objective",
        "query": "Спецификация аппаратного SPI контроллера STM32: регистры CR1/CR2, биты конфигурации и временные диаграммы",
        "report_type": "research_report",
        "baseline": "ptqvhalj",
    },
    {
        "id": "stm32_2",
        "name": "STM32 SPI [2/2]",
        "topic": "STM32 SPI",
        "profile": "hardware",
        "tone": "Objective",
        "query": "Спецификация аппаратного SPI контроллера STM32: регистры CR1/CR2, биты конфигурации и временные диаграммы",
        "report_type": "research_report",
        "baseline": "ptqvhalj",
    },
    # 2. ESP32 I2C
    {
        "id": "esp32_1",
        "name": "ESP32 I2C [1/2]",
        "topic": "ESP32 I2C",
        "profile": "hardware",
        "tone": "Objective",
        "query": "Спецификация аппаратного I2C контроллера ESP32: регистры конфигурации, аппаратный glitch-фильтр и лимиты частоты шины",
        "report_type": "research_report",
        "baseline": "bvj7whpl",
    },
    {
        "id": "esp32_2",
        "name": "ESP32 I2C [2/2]",
        "topic": "ESP32 I2C",
        "profile": "hardware",
        "tone": "Objective",
        "query": "Спецификация аппаратного I2C контроллера ESP32: регистры конфигурации, аппаратный glitch-фильтр и лимиты частоты шины",
        "report_type": "research_report",
        "baseline": "bvj7whpl",
    },
    # 3. DPDK rte_ring
    {
        "id": "dpdk_1",
        "name": "DPDK rte_ring [1/2]",
        "topic": "DPDK rte_ring",
        "profile": "systems",
        "tone": "Objective",
        "query": "Архитектура кольцевого буфера DPDK rte_ring",
        "report_type": "research_report",
        "baseline": "qmlhccz2",
    },
    {
        "id": "dpdk_2",
        "name": "DPDK rte_ring [2/2]",
        "topic": "DPDK rte_ring",
        "profile": "systems",
        "tone": "Objective",
        "query": "Архитектура кольцевого буфера DPDK rte_ring",
        "report_type": "research_report",
        "baseline": "qmlhccz2",
    },
]

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\u3000-\u303f\uff00-\uffef\uac00-\ud7af]")
_CYR_RE = re.compile(r"[\u0400-\u04ff]")


def detect_subquery_lang(sq: str) -> str:
    if _CJK_RE.search(sq):
        return "CJK"
    if _CYR_RE.search(sq):
        return "Russian/Cyrillic"
    return "English"


def analyze_artifacts(md_path: Path, json_path: Optional[Path]) -> Dict[str, Any]:
    md_content = ""
    if md_path.exists():
        with open(md_path, "r", encoding="utf-8") as f:
            md_content = f.read()

    subqueries: List[str] = []
    sources: List[str] = []
    context_chunks: List[str] = []

    if json_path and json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                trace_data = json.load(f)
            events = trace_data.get("events", []) if isinstance(trace_data, dict) else trace_data
            for ev in events:
                data = ev.get("data", {}) if isinstance(ev, dict) else {}
                c = data.get("content", "")
                if c == "running_subquery_research":
                    m = re.search(r"'([^']+)'", data.get("output", ""))
                    if m and m.group(1) not in subqueries:
                        subqueries.append(m.group(1))
                elif c == "added_source_url":
                    meta = data.get("metadata")
                    if meta and meta not in sources:
                        sources.append(meta)

            content_dict = trace_data.get("content", {}) if isinstance(trace_data, dict) else {}
            if not sources:
                sources = content_dict.get("sources", []) or trace_data.get("sources", [])
            raw_ctx = content_dict.get("context", [])
            if isinstance(raw_ctx, list):
                context_chunks = raw_ctx
            elif isinstance(raw_ctx, str):
                context_chunks = [raw_ctx]
        except Exception as e:
            print(f"Error reading trace: {e}")

    # Extract domains
    domains = set()
    for s in sources:
        try:
            parsed = urlparse(s)
            host = parsed.netloc.lower()
            if host:
                domains.add(host)
        except Exception:
            pass
    sorted_domains = sorted(domains)

    # Check sources section count
    sources_pattern = re.compile(
        r"(?im)^(?:#{1,3}\s+|\*{2}\s*)(?:Источники|Ссылки|Список литературы|Список источников|"
        r"Список использованных источников|References|Sources|Bibliography):?\*{0,2}\b"
    )
    sources_matches = sources_pattern.findall(md_content)
    sources_section_count = len(sources_matches)

    has_warning_banner = "> ⚠️ **Проверка фактов:**" in md_content
    inline_warnings_count = md_content.count("⚠️[не найдено в источниках]")
    cjk_warnings_count = md_content.count("⚠️[CJK]")

    # Check subquery languages and reference manual presence
    subquery_langs = [detect_subquery_lang(sq) for sq in subqueries]
    has_ref_manual = any("reference manual" in sq.lower() for sq in subqueries)

    cjk_after_fragments = count_cjk_fragments(md_content)

    return {
        "report_chars": len(md_content),
        "subqueries": subqueries,
        "subquery_langs": subquery_langs,
        "has_ref_manual": has_ref_manual,
        "sources": sources,
        "domains": sorted_domains,
        "context_chunks_count": len(context_chunks),
        "sources_section_count": sources_section_count,
        "has_warning_banner": has_warning_banner,
        "inline_warnings_count": inline_warnings_count,
        "cjk_warnings_count": cjk_warnings_count,
        "cjk_after_fragments": cjk_after_fragments,
    }


async def run_task(task_idx: int) -> Dict[str, Any]:
    task = TASKS[task_idx]
    settings = get_settings()

    gptr_client = GPTRClient(
        ws_url=settings.gptr_ws_url,
        idle_timeout_s=settings.run_idle_timeout_s,
        total_timeout_s=settings.run_total_timeout_s,
        max_size_mb=settings.ws_max_size_mb,
    )

    runner = ResearchRunner(settings=settings, gptr_client=gptr_client)
    store = StoreService(settings.database_url)

    run_id = generate_run_id()
    user_id = int(os.environ["TELEGRAM_ALLOWED_USER_IDS"].split(",")[0])

    print(f"\n==================================================", flush=True)
    print(f"🚀 Запуск прогона [{task_idx+1}/{len(TASKS)}]: {task['name']}", flush=True)
    print(f"📌 Тема: {task['query']}", flush=True)
    print(f"🎯 Профиль: {task['profile']} | 🎭 Тон: {task['tone']}", flush=True)
    print(f"🔑 Run ID: {run_id}", flush=True)
    print(f"==================================================", flush=True)

    now = datetime.now(timezone.utc)
    try:
        await store.create_run(
            RunRecord(
                run_id=run_id,
                user_id=user_id,
                chat_id=user_id,
                status_msg_id=1,
                request={
                    "query": task["query"],
                    "profile_id": task["profile"],
                    "report_type": task["report_type"],
                    "tone": task["tone"],
                    "report_source": "web",
                },
                status=RunStatus.RUNNING.value,
                stage=Stage.PLANNING.value,
                created_at=now,
                started_at=now,
            )
        )
    except Exception as e:
        print(f"Warning: could not create run in DB: {e}", flush=True)

    req = ResearchRequest(
        user_id=user_id,
        chat_id=user_id,
        status_msg_id=1,
        query=task["query"],
        run_id=run_id,
        profile_id=task["profile"],
        tone=task["tone"],
        report_type=task["report_type"],
        report_source="web",
    )

    last_stage: Optional[Stage] = None
    latest_snapshot: Optional[ProgressSnapshot] = None

    async def on_progress(snapshot: ProgressSnapshot) -> None:
        nonlocal last_stage, latest_snapshot
        latest_snapshot = snapshot
        if snapshot.stage != last_stage:
            last_stage = snapshot.stage
            try:
                await store.update_run(
                    run_id,
                    stage=snapshot.stage.value,
                    sources=list(snapshot.sources),
                )
            except Exception:
                pass
            print(f"[{run_id}] Stage: {snapshot.stage.name} | Sources: {len(snapshot.sources)}", flush=True)

    res = await runner.run_task(req=req, on_progress=on_progress)

    if res.success:
        try:
            await store.update_run(
                run_id,
                status=RunStatus.COMPLETED.value,
                stage=Stage.COMPLETED.value,
                finished_at=datetime.now(timezone.utc),
                sources=list(latest_snapshot.sources) if latest_snapshot else [],
                report_chars=res.report_chars,
                artifacts=res.organized_files,
                quality={"passed": True, "grounding": res.grounding},
            )
        except Exception as e:
            print(f"Warning: could not complete run in DB: {e}", flush=True)
        print(f"[{run_id}] ✅ COMPLETED in {res.duration_s:.1f}s, chars: {res.report_chars}", flush=True)
    else:
        try:
            await store.update_run(
                run_id,
                status=RunStatus.FAILED.value,
                stage=Stage.FAILED.value,
                finished_at=datetime.now(timezone.utc),
                error=f"{res.error_type}: {res.error_message}",
                sources=list(latest_snapshot.sources) if latest_snapshot else [],
            )
        except Exception as e:
            print(f"Warning: could not fail run in DB: {e}", flush=True)
        print(f"[{run_id}] ❌ FAILED: {res.error_type} - {res.error_message}", flush=True)

    md_path = Path(res.organized_files.get("md", ""))
    json_path = Path(res.organized_files.get("json", "")) if "json" in res.organized_files else None
    if not json_path or not json_path.exists():
        if md_path.exists():
            candidate = md_path.parent / "trace.json"
            if candidate.exists():
                json_path = candidate

    analysis = analyze_artifacts(md_path, json_path)
    analysis["run_id"] = run_id
    analysis["task"] = task
    analysis["duration_s"] = res.duration_s
    analysis["success"] = res.success
    analysis["organized_files"] = res.organized_files
    analysis["grounding"] = res.grounding or {}

    gr = res.grounding or {}
    print(f"\n--- Метрики прогона {run_id} ({task['name']}) ---", flush=True)
    print(f"Длительность: {res.duration_s:.1f}с | Символов: {res.report_chars}", flush=True)
    print(f"Подзапросы ({len(analysis['subqueries'])}):", flush=True)
    for sq, lang in zip(analysis["subqueries"], analysis["subquery_langs"]):
        print(f"  • [{lang}] {sq}", flush=True)
    print(f"Есть ли подзапрос с reference manual: {'ДА' if analysis['has_ref_manual'] else 'НЕТ'}", flush=True)
    print(f"Домены источников ({len(analysis['domains'])}): {', '.join(analysis['domains'])}", flush=True)
    print(f"CJK до перевода: {gr.get('cjk_before', 0)} | CJK после перевода: {gr.get('cjk_after', 0)} (фрагментов в отчёте: {analysis['cjk_after_fragments']})", flush=True)
    print(f"Раздел источников: {analysis['sources_section_count']} шт. (ровно один: {'ДА' if analysis['sources_section_count'] == 1 else 'НЕТ'})", flush=True)
    print(f"Grounding rate: {gr.get('rate', 0.0):.4f} ({gr.get('verified_count', 0)}/{gr.get('verified_count', 0)+gr.get('ungrounded_count', 0)})", flush=True)
    print(f"Помеченные факты ({len(gr.get('ungrounded_facts', []))}): {gr.get('ungrounded_facts', [])}", flush=True)
    print(f"Пометок в тексте: {analysis['inline_warnings_count']}", flush=True)
    print(f"--------------------------------------------------\n", flush=True)

    return analysis


async def main() -> None:
    task_arg = sys.argv[1] if len(sys.argv) > 1 else None
    if task_arg is not None:
        idx = int(task_arg)
        await run_task(idx)
    else:
        results = []
        for i in range(len(TASKS)):
            res = await run_task(i)
            results.append(res)
            if i < len(TASKS) - 1:
                print("Пауза 10 секунд перед следующим прогоном...", flush=True)
                await asyncio.sleep(10)

        print("\n" + "=" * 90, flush=True)
        print("ИТОГОВАЯ СВОДКА ФИНАЛЬНОГО КРУГА ЭТАПА 5 (6 ПРОГОНОВ):", flush=True)
        print("=" * 90, flush=True)
        for r in results:
            t = r["task"]
            gr = r.get("grounding", {})
            print(f"\n[{r['run_id']}] {t['name']}", flush=True)
            print(f"  Тема: {t['query']}", flush=True)
            print(f"  Профиль: {t['profile']} | Тон: {t['tone']}", flush=True)
            print(f"  Длительность: {r['duration_s']:.1f}с | Символов: {r['report_chars']}", flush=True)
            print(f"  Подзапросы ({len(r['subqueries'])}):", flush=True)
            for sq, lang in zip(r["subqueries"], r["subquery_langs"]):
                print(f"    - [{lang}] {sq}", flush=True)
            print(f"  Подзапрос с reference manual: {'ДА' if r['has_ref_manual'] else 'НЕТ'}", flush=True)
            print(f"  Домены ({len(r['domains'])}): {', '.join(r['domains'])}", flush=True)
            print(f"  CJK до/после: {gr.get('cjk_before', 0)} -> {gr.get('cjk_after', 0)}", flush=True)
            print(f"  Раздел источников: {r['sources_section_count']} (ровно один: {'ДА' if r['sources_section_count'] == 1 else 'НЕТ'})", flush=True)
            print(f"  Grounding rate: {gr.get('rate', 0.0):.4f} ({gr.get('verified_count', 0)}/{gr.get('verified_count', 0)+gr.get('ungrounded_count', 0)})", flush=True)
            print(f"  Помеченные факты: {gr.get('ungrounded_facts', [])}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
