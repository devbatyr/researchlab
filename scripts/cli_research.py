#!/usr/bin/env python3
"""
CLI tool for running autonomous research tasks using the ResearchRunner service.
"""

import asyncio
import os
import sys
from pathlib import Path

# Add telegram_bot directory to python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "telegram_bot"))

from app.config import get_settings  # noqa: E402
from app.domain.models import ProgressSnapshot, ResearchRequest, Stage  # noqa: E402
from app.services.gptr_client import GPTRClient  # noqa: E402
from app.services.runner import ResearchRunner  # noqa: E402


async def run_cli() -> None:
    if len(sys.argv) < 2:
        print("Использование: ./scripts/cli_research.py \"Ваш запрос для исследования\" [profile_id] [report_type]")
        print("Пример: ./scripts/cli_research.py \"Архитектура io_uring в ядре Linux\" systems detailed_report")
        print("\nПрофили: systems, hardware, local_ai, due_diligence, general")
        print("Типы отчетов: detailed_report (дефолт), research_report, outline_report")
        sys.exit(1)

    query = sys.argv[1]
    profile_id = sys.argv[2] if len(sys.argv) > 2 else "systems"
    report_type = sys.argv[3] if len(sys.argv) > 3 else "detailed_report"

    # Allow CLI override for WS URL (e.g. NodePort 30880 or localhost:8000)
    settings = get_settings()
    ws_override = os.environ.get("GPTR_WS_URL")
    if ws_override:
        settings.gptr_ws_url = ws_override

    # Ensure outputs directory on host
    if not os.path.exists(settings.outputs_dir) and not settings.outputs_dir.startswith("/app"):
        pass
    else:
        # Fallback to local repo outputs if /app default is configured but we are on host
        if settings.outputs_dir == "/app/outputs" and not os.path.exists("/app/outputs"):
            settings.outputs_dir = str(ROOT_DIR / "outputs")

    print(f"🚀 Запуск исследования:")
    print(f"📌 Тема: {query}")
    print(f"🎯 Профиль: {profile_id}")
    print(f"📊 Режим: {report_type}")
    print(f"🌐 WebSocket URL: {settings.gptr_ws_url}")
    print(f"📁 Папка сохранения: {settings.outputs_dir}\n")

    gptr_client = GPTRClient(
        ws_url=settings.gptr_ws_url,
        idle_timeout_s=settings.run_idle_timeout_s,
        total_timeout_s=settings.run_total_timeout_s,
        max_size_mb=settings.ws_max_size_mb
    )

    runner = ResearchRunner(settings=settings, gptr_client=gptr_client)

    req = ResearchRequest(
        user_id=1,
        chat_id=1,
        status_msg_id=1,
        query=query,
        profile_id=profile_id,
        report_type=report_type,
        tone="Analytical",
        report_source="web"
    )

    async def on_progress(snapshot: ProgressSnapshot) -> None:
        stage_name = snapshot.stage.name
        log_text = (snapshot.last_log or "").strip().replace("\n", " ")
        if len(log_text) > 100:
            log_text = log_text[:97] + "..."
        if log_text:
            print(f"[{stage_name}] {log_text}")

    result = await runner.run_task(req=req, on_progress=on_progress)

    if result.success:
        print("\n" + "=" * 60)
        print("✅ Исследование успешно завершено!")
        print(f"⏱️ Длительность: {result.duration_s:.1f} с")
        print(f"📄 Длина отчёта: {len(result.report_content.strip())} символов")
        print("📁 Сохранённые файлы:")
        for ext, path in result.organized_files.items():
            print(f"   • {ext.upper()}: {path}")
        print("=" * 60)
    else:
        print("\n" + "=" * 60)
        print(f"❌ Ошибка исследования ({result.error_type}):")
        print(f"{result.error_message}")
        print("=" * 60)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_cli())
