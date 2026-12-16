#!/usr/bin/env python3
"""
P23 Verification Script.
Executes 4 summary runs across profiles with recommended tone + DPDK rte_ring with 2 tones.
Collects metrics: run_id, subqueries from trace, total sources & trash sources, CJK count, sources list presence.
"""

import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Ensure telegram_bot is in sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
if (ROOT_DIR / "telegram_bot").exists():
    sys.path.insert(0, str(ROOT_DIR / "telegram_bot"))

from app.config import get_settings
from app.domain.models import ProgressSnapshot, ResearchRequest, RunRecord, RunStatus, Stage, generate_run_id
from app.domain.language import detect_language
from app.services.gptr_client import GPTRClient
from app.services.runner import ResearchRunner
from app.services.store import StoreService

TASKS = [
    {
        "name": "Hardware (Objective)",
        "profile": "hardware",
        "tone": "Objective",
        "query": "Спецификация аппаратного SPI контроллера STM32: регистры CR1/CR2, биты конфигурации и временные диаграммы",
        "report_type": "research_report",
    },
    {
        "name": "Local AI (Explanatory)",
        "profile": "local_ai",
        "tone": "Explanatory",
        "query": "Механизм квантования GGUF (Q4_K_M vs Q8_0) в llama.cpp: влияние на потребление VRAM и точность перплексии",
        "report_type": "research_report",
    },
    {
        "name": "Due Diligence (Critical)",
        "profile": "due_diligence",
        "tone": "Critical",
        "query": "Анализ рисков лицензирования и активности поддержки форка Valkey по сравнению с Redis",
        "report_type": "research_report",
    },
    {
        "name": "Systems (Analytical)",
        "profile": "systems",
        "tone": "Analytical",
        "query": "Механизмы zero-copy передачи данных в ядре Linux: splice, sendfile и vmsplice",
        "report_type": "research_report",
    },
    {
        "name": "DPDK rte_ring (Analytical)",
        "profile": "systems",
        "tone": "Analytical",
        "query": "Архитектура кольцевого буфера DPDK rte_ring",
        "report_type": "research_report",
    },
    {
        "name": "DPDK rte_ring (Objective)",
        "profile": "systems",
        "tone": "Objective",
        "query": "Архитектура кольцевого буфера DPDK rte_ring",
        "report_type": "research_report",
    },
]


def analyze_report_and_trace(report_path: Path, trace_path: Optional[Path]) -> Dict[str, Any]:
    res: Dict[str, Any] = {
        "report_chars": 0,
        "cjk_count": 0,
        "has_sources_list": False,
        "subqueries": [],
        "sources": [],
    }

    if report_path.exists():
        text = report_path.read_text(encoding="utf-8")
        res["report_chars"] = len(text)
        # CJK characters regex
        cjk_matches = re.findall(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]", text)
        res["cjk_count"] = len(cjk_matches)

        # Check for sources list in report
        has_sources = False
        lower_text = text.lower()
        if (
            "## источники" in lower_text
            or "## references" in lower_text
            or "## sources" in lower_text
            or "## список источников" in lower_text
            or "### references" in lower_text
            or "### источники" in lower_text
            or "## ссылки" in lower_text
            or "### ссылки" in lower_text
        ):
            has_sources = True
        elif re.search(r"\[\d+\]:\s*https?://", text):
            has_sources = True
        res["has_sources_list"] = has_sources

    if trace_path and trace_path.exists():
        try:
            with open(trace_path, "r", encoding="utf-8") as f:
                trace_data = json.load(f)
            events = trace_data.get("events", []) if isinstance(trace_data, dict) else trace_data
            for e in events:
                data = e.get("data", {}) if isinstance(e, dict) else {}
                content = data.get("content", "")
                if content == "subqueries":
                    meta = data.get("metadata", [])
                    if isinstance(meta, list):
                        res["subqueries"] = meta
                    elif isinstance(meta, str):
                        res["subqueries"] = [meta]
                elif content == "added_source_url":
                    url = data.get("metadata", "")
                    if url and url not in res["sources"]:
                        res["sources"].append(url)
        except Exception as e:
            print(f"Error reading trace: {e}")

    return res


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
    lang = detect_language(task["query"])
    user_id = int(os.environ["TELEGRAM_ALLOWED_USER_IDS"].split(",")[0])

    print(f"\n==================================================")
    print(f"🚀 Запуск задачи [{task_idx+1}/{len(TASKS)}]: {task['name']}")
    print(f"📌 Тема: {task['query']}")
    print(f"🎯 Профиль: {task['profile']} | 🎭 Тон: {task['tone']} | 📊 Режим: {task['report_type']}")
    print(f"🔑 Run ID: {run_id}")
    print(f"==================================================")

    # Register in DB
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

    # Analyze results
    md_path = Path(res.organized_files.get("md", ""))
    json_path = Path(res.organized_files.get("json", "")) if "json" in res.organized_files else None
    if not json_path or not json_path.exists():
        # check in task dir
        if md_path.exists():
            candidate = md_path.parent / "trace.json"
            if candidate.exists():
                json_path = candidate

    analysis = analyze_report_and_trace(md_path, json_path)
    analysis["run_id"] = run_id
    analysis["task"] = task
    analysis["duration_s"] = res.duration_s
    analysis["success"] = res.success
    analysis["organized_files"] = res.organized_files

    print(f"\n--- Анализ прогона {run_id} ---")
    print(f"Подзапросы ({len(analysis['subqueries'])}):")
    for sq in analysis["subqueries"]:
        print(f"  • {sq}")
    print(f"Источники всего: {len(analysis['sources'])}")
    for s in analysis["sources"]:
        print(f"  - {s}")
    print(f"CJK символов: {analysis['cjk_count']}")
    print(f"Список источников в отчете: {'Да' if analysis['has_sources_list'] else 'Нет'}")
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
                print("Ожидание 5 секунд перед следующим прогоном...")
                await asyncio.sleep(5)

        print("\n" + "=" * 70)
        print("ИТОГОВЫЙ ОТЧЕТ ПО ВСЕМ 6 ПРОГОНАМ:")
        print("=" * 70)
        for r in results:
            t = r["task"]
            print(f"\n[{r['run_id']}] {t['name']}")
            print(f"  Тема: {t['query']}")
            print(f"  Профиль: {t['profile']} | Тон: {t['tone']}")
            print(f"  Длительность: {r['duration_s']:.1f}с | Читаемых символов: {r['report_chars']}")
            print(f"  Подзапросы ({len(r['subqueries'])}):")
            for sq in r["subqueries"]:
                print(f"    * {sq}")
            print(f"  Число источников: {len(r['sources'])}")
            print(f"  CJK иероглифов: {r['cjk_count']}")
            print(f"  Список источников в тексте: {'Есть' if r['has_sources_list'] else 'НЕТ'}")


if __name__ == "__main__":
    asyncio.run(main())
