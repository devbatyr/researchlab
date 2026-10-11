#!/usr/bin/env python3
"""
Trigger a live research run through the Telegram bot flow for user 212469653.
Uses the exact same execute_research_flow function that the Telegram bot handler uses,
sending real status messages, summaries, and documents to Telegram.
"""

import asyncio
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

# Add telegram_bot and root to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, "/app")
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "telegram_bot"))

from aiogram import Bot  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.domain.grounding import count_cjk_fragments  # noqa: E402
from app.domain.models import ResearchRequest, RunRecord, RunStatus, Stage, generate_run_id  # noqa: E402
from app.domain.profiles import get_profile  # noqa: E402
from app.bot.handlers.research import execute_research_flow  # noqa: E402
from app.services.gptr_client import GPTRClient  # noqa: E402
from app.services.runner import ResearchRunner  # noqa: E402
from app.services.store import StoreService  # noqa: E402


logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_telegram_research")


async def main():
    settings = get_settings()

    query = "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams"
    profile_id = "hardware"
    report_type = "research_report"
    user_id = 212469653
    chat_id = 212469653

    profile = get_profile(profile_id)
    tone = profile.get("recommended_tone", "Objective")

    logger.info("Initializing research run through Telegram for user %d...", user_id)
    logger.info("Topic: %s", query)
    logger.info("Profile: %s (Tone: %s)", profile_id, tone)
    logger.info("Model: %s", settings.smart_llm_model)

    bot = Bot(token=settings.telegram_bot_token)
    store = StoreService(settings.database_url) if settings.database_url else None

    # Send initial status message to user in Telegram
    init_text = (
        f"⏳ <b>Инициализация исследования...</b>\n"
        f"📌 <b>Тема:</b> <i>«{query}»</i>\n"
        f"🎯 <b>Профиль:</b> {profile.get('title', profile_id)}\n"
        f"⚡ <b>Тон:</b> {tone}"
    )
    status_msg = await bot.send_message(
        chat_id=chat_id,
        text=init_text,
        parse_mode="HTML"
    )
    logger.info("Initial Telegram status message sent: id=%d", status_msg.message_id)

    run_id = generate_run_id()
    req = ResearchRequest(
        user_id=user_id,
        chat_id=chat_id,
        status_msg_id=status_msg.message_id,
        query=query,
        profile_id=profile_id,
        report_type=report_type,
        tone=tone,
        report_source="web",
        run_id=run_id,
    )

    if store:
        now = datetime.now(timezone.utc)
        await store.create_run(
            RunRecord(
                run_id=run_id,
                user_id=user_id,
                chat_id=chat_id,
                status_msg_id=status_msg.message_id,
                request={
                    "query": query,
                    "profile_id": profile_id,
                    "report_type": report_type,
                    "tone": tone,
                    "report_source": "web",
                },
                status=RunStatus.RUNNING.value,
                stage=Stage.PLANNING.value,
                created_at=now,
                started_at=now,
            )
        )
        await store.save_user_prefs(
            user_id=user_id,
            profile=profile_id,
            tone=tone,
            report_type=report_type,
            source="web",
        )

    gptr_client = GPTRClient(
        ws_url=settings.gptr_ws_url,
        idle_timeout_s=settings.run_idle_timeout_s,
        total_timeout_s=settings.run_total_timeout_s,
        max_size_mb=settings.ws_max_size_mb,
    )
    runner = ResearchRunner(settings=settings, gptr_client=gptr_client)

    start_time = time.time()
    try:
        await execute_research_flow(
            bot=bot,
            settings=settings,
            runner=runner,
            req=req,
            profile=profile,
            state=AsyncMock(),
            store=store,
        )
    finally:
        await bot.session.close()
        if store:
            await store.close()

    elapsed = time.time() - start_time
    logger.info("Run finished in %.1f seconds.", elapsed)

    # Now verify the result in store and outputs
    run_rec = None
    if settings.database_url:
        st = StoreService(settings.database_url)
        run_rec = await st.get_run(run_id)
        await st.close()

    if run_rec:
        logger.info("Run in DB: status=%s, chars=%s, artifacts=%s", run_rec.status, run_rec.report_chars, run_rec.artifacts)

    # Locate report.md
    report_path = None
    if run_rec and run_rec.artifacts:
        art_md = run_rec.artifacts.get("md")
        if art_md:
            if art_md.startswith("/app/outputs/"):
                report_path = str(ROOT_DIR / art_md[len("/app/"):])
            elif art_md.startswith("outputs/"):
                report_path = str(ROOT_DIR / art_md)
            else:
                report_path = str(ROOT_DIR / "outputs" / art_md)

    if not report_path or not os.path.exists(report_path):
        # Scan outputs for matching directory
        for p in Path(ROOT_DIR / "outputs").rglob(f"*{run_id}*/report.md"):
            report_path = str(p)
            break

    print("\n" + "=" * 60)
    print(f"RUN RESULT SUMMARY (Telegram run {run_id}):")
    print(f"Run ID: {run_id}")
    print(f"Elapsed Time: {elapsed:.1f} s")
    print(f"Report Path: {report_path}")

    if report_path and os.path.exists(report_path):
        with open(report_path, "r", encoding="utf-8") as f:
            text = f.read()

        chars = len(text)
        cjk_count = count_cjk_fragments(text)
        print(f"Characters: {chars}")
        print(f"CJK fragments: {cjk_count}")

        # Check sources section and last line before sources
        m_sources = re.search(r"\n(#{1,4}\s+(?:References|Sources|Список источников|Источники)[^\n]*)\n", text, re.IGNORECASE)
        if m_sources:
            body_before = text[:m_sources.start()].strip()
            last_line = body_before.splitlines()[-1] if body_before.splitlines() else ""
            print(f"Sources section found: '{m_sources.group(1).strip()}'")
            print(f"Last line before sources: '{last_line}'")
        else:
            print("Sources section NOT found via regex!")

        # Check banner
        if "> ⚠️ **Warning: Report truncated.**" in text:
            print("TRUNCATION DETECTED in report!")
        else:
            print("Truncation: None (clean completion)")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    asyncio.run(main())
