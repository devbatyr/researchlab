#!/usr/bin/env python3
"""Stage 5 Baseline Verification Script.

Executes 3 baseline research runs with UNMODIFIED OLD PROMPTS:
1. STM32 SPI (Hardware / Objective)
2. ESP32 I2C (Hardware / Objective)
3. DPDK rte_ring (Systems / Objective)

Measures: run_id, subqueries, sources, CJK, context capture in trace.json,
grounding_rate, ungrounded registers/hex, and report annotations.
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

# Ensure telegram_bot is in sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
if (ROOT_DIR / "telegram_bot").exists():
    sys.path.insert(0, str(ROOT_DIR / "telegram_bot"))
if Path("/app").exists():
    sys.path.insert(0, "/app")

from app.config import get_settings
from app.domain.language import detect_language
from app.domain.models import ProgressSnapshot, ResearchRequest, RunRecord, RunStatus, Stage, generate_run_id
from app.services.gptr_client import GPTRClient
from app.services.runner import ResearchRunner
from app.services.store import StoreService

TASKS = [
    {
        "name": "STM32 SPI",
        "profile": "hardware",
        "tone": "Objective",
        "query": "Спецификация аппаратного SPI контроллера STM32: регистры CR1/CR2, биты конфигурации и временные диаграммы",
        "report_type": "research_report",
        "baseline_comparison": "ptqvhalj",
    },
    {
        "name": "ESP32 I2C",
        "profile": "hardware",
        "tone": "Objective",
        "query": "Спецификация аппаратного I2C контроллера ESP32: регистры конфигурации, аппаратный glitch-фильтр и лимиты частоты шины",
        "report_type": "research_report",
        "baseline_comparison": "bvj7whpl",
    },
    {
        "name": "DPDK rte_ring",
        "profile": "systems",
        "tone": "Objective",
        "query": "Архитектура кольцевого буфера DPDK rte_ring",
        "report_type": "research_report",
        "baseline_comparison": "qmlhccz2",
    },
]

TRASH_PATTERNS = [
    re.compile(r"chipdip\.ru", re.IGNORECASE),
    re.compile(r"habr\.com", re.IGNORECASE),
    re.compile(r"youtube\.com", re.IGNORECASE),
    re.compile(r"youtu\.be", re.IGNORECASE),
    re.compile(r"aliexpress", re.IGNORECASE),
    re.compile(r"wikipedia\.org", re.IGNORECASE),
]


def count_cjk(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]", text))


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


    trash_sources = [s for s in sources if any(p.search(s) for p in TRASH_PATTERNS)]

    # Check sources section
    sources_pat = re.compile(
        r"(?im)^#{1,3}\s+(?:Источники|Ссылки|Список литературы|Список источников|"
        r"Список использованных источников|References|Sources|Bibliography)\b"
    )

    has_sources = bool(sources_pat.search(md_content))
    auto_sources = "## Источники (собраны автоматически)" in md_content
    has_warning_banner = "> ⚠️ **Проверка фактов:**" in md_content
    inline_warnings_count = md_content.count("⚠️[не найдено в источниках]")

    return {
        "report_chars": len(md_content),
        "cjk_count": count_cjk(md_content),
        "subqueries": subqueries,
        "sources": sources,
        "trash_sources": trash_sources,
        "context_chunks_count": len(context_chunks),
        "has_sources": has_sources,
        "auto_sources": auto_sources,
        "has_warning_banner": has_warning_banner,
        "inline_warnings_count": inline_warnings_count,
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

    print(f"\n==================================================")
    print(f"🚀 Запуск задачи [{task_idx+1}/{len(TASKS)}]: {task['name']}")
    print(f"📌 Тема: {task['query']}")
    print(f"🎯 Профиль: {task['profile']} | 🎭 Тон: {task['tone']}")
    print(f"🔑 Run ID: {run_id} (сравнение с {task['baseline_comparison']})")
    print(f"==================================================")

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
        print(f"Warning: could not create run in DB: {e}")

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
            print(f"[{run_id}] Stage: {snapshot.stage.name} | Sources: {len(snapshot.sources)}")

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
            print(f"Warning: could not complete run in DB: {e}")
        print(f"[{run_id}] ✅ COMPLETED in {res.duration_s:.1f}s, chars: {res.report_chars}")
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
            print(f"Warning: could not fail run in DB: {e}")
        print(f"[{run_id}] ❌ FAILED: {res.error_type} - {res.error_message}")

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
    analysis["grounding"] = res.grounding

    print(f"\n--- Метрики прогона {run_id} ({task['name']}) ---")
    print(f"Длительность: {res.duration_s:.1f}с")
    print(f"Контекст в trace: {analysis['context_chunks_count']} фрагментов")
    print(f"Подзапросы ({len(analysis['subqueries'])}):")
    for sq in analysis["subqueries"]:
        print(f"  • {sq}")
    print(f"Источников: {len(analysis['sources'])} (мусорных: {len(analysis['trash_sources'])})")
    print(f"CJK символов: {analysis['cjk_count']}")
    print(f"Список источников в тексте: {'Есть' if analysis['has_sources'] else 'НЕТ'} (авто: {analysis['auto_sources']})")
    gr = res.grounding or {}
    print(f"Grounding rate: {gr.get('rate', 0.0):.4f}")
    print(f"Подтверждено фактов: {gr.get('verified_count', 0)}")
    print(f"Не подтверждено: {gr.get('ungrounded_count', 0)}")
    print(f"Неподтверждённые регистры/hex ({len(gr.get('ungrounded_registers_hex', []))}): {gr.get('ungrounded_registers_hex', [])}")
    print(f"Пометок в тексте report.md: {analysis['inline_warnings_count']}")
    print(f"Баннер в начале: {'Да' if analysis['has_warning_banner'] else 'Нет'}")
    print(f"--------------------------------------------------\n")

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
                print("Пауза 10 секунд перед следующим прогоном...")
                await asyncio.sleep(10)

        print("\n" + "=" * 80)
        print("ИТОГОВАЯ СВОДКА ПО 3 БАЗОВЫМ ПРОГОНАМ (СТАРЫЕ ПРОМПТЫ):")
        print("=" * 80)
        for r in results:
            t = r["task"]
            gr = r.get("grounding", {})
            print(f"\n[{r['run_id']}] {t['name']} (сравнение с {t['baseline_comparison']})")
            print(f"  Тема: {t['query']}")
            print(f"  Профиль: {t['profile']} | Тон: {t['tone']}")
            print(f"  Длительность: {r['duration_s']:.1f}с | Символов: {r['report_chars']}")
            print(f"  Контекст сохранён в trace: {r['context_chunks_count']} фрагментов")
            print(f"  Источники: всего {len(r['sources'])}, мусор: {len(r['trash_sources'])}, список в отчёте: {'Есть' if r['has_sources'] else 'НЕТ'}")
            print(f"  CJK: {r['cjk_count']}")
            print(f"  Grounding rate: {gr.get('rate', 0.0):.4f} ({gr.get('verified_count', 0)}/{gr.get('verified_count', 0)+gr.get('ungrounded_count', 0)})")
            print(f"  Неподтверждённые регистры/hex: {gr.get('ungrounded_registers_hex', [])}")
            print(f"  Пометок в тексте: {r['inline_warnings_count']}")


if __name__ == "__main__":
    asyncio.run(main())
