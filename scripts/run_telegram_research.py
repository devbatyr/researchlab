#!/usr/bin/env python3
"""
Trigger a live research run through the Telegram bot flow for the first user in TELEGRAM_ALLOWED_USER_IDS.
Uses the exact same execute_research_flow function that the Telegram bot handler uses,
sending real status messages, summaries, and documents to Telegram.
"""

import argparse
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


def parse_args():
    parser = argparse.ArgumentParser(description="Trigger research run through Telegram bot flow.")
    parser.add_argument("--query", "-q", default="STM32 hardware SPI controller: CR1/CR2 register bitfields and baud rate configuration", help="Research query")
    parser.add_argument("--source", "-s", default="my_docs", help="Report source (web, my_docs)")
    parser.add_argument("--profile", "-p", default="hardware", help="Profile (hardware, systems, etc.)")
    parser.add_argument("--mode", "-m", default="research_report", help="Report mode (research_report, detailed_report)")
    parser.add_argument("--tone", "-t", default="", help="Tone (Objective, Analytical, etc.)")
    return parser.parse_args()


async def main():
    args = parse_args()
    settings = get_settings()

    query = args.query.strip()
    profile_id = args.profile.strip()
    report_type = args.mode.strip()
    report_source = args.source.strip()
    user_id = int(os.environ["TELEGRAM_ALLOWED_USER_IDS"].split(",")[0])
    chat_id = user_id

    profile = get_profile(profile_id)
    tone = args.tone.strip() or profile.get("recommended_tone", "Objective")

    logger.info("Initializing research run through Telegram for user %d...", user_id)
    logger.info("Topic: %s", query)
    logger.info("Profile: %s (Tone: %s)", profile_id, tone)
    logger.info("Source: %s", report_source)
    logger.info("Mode: %s", report_type)
    logger.info("Model: %s", settings.smart_llm_model)

    bot = Bot(token=settings.telegram_bot_token)
    store = StoreService(settings.database_url) if settings.database_url else None

    # Send initial status message to user in Telegram
    src_title = "📁 Мои документы" if report_source == "my_docs" else "🌐 Интернет"
    init_text = (
        f"⏳ <b>Инициализация исследования ({src_title})...</b>\n"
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
        report_source=report_source,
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
                    "report_source": report_source,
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
            source=report_source,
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

    # Locate report.md and trace.json
    report_path = None
    trace_path = None
    if run_rec and run_rec.artifacts:
        art_md = run_rec.artifacts.get("md")
        art_json = run_rec.artifacts.get("json")
        if art_md:
            if art_md.startswith("/app/outputs/"):
                report_path = str(ROOT_DIR / art_md[len("/app/"):])
            elif art_md.startswith("outputs/"):
                report_path = str(ROOT_DIR / art_md)
            else:
                report_path = str(ROOT_DIR / "outputs" / art_md)
        if art_json:
            if art_json.startswith("/app/outputs/"):
                trace_path = str(ROOT_DIR / art_json[len("/app/"):])
            elif art_json.startswith("outputs/"):
                trace_path = str(ROOT_DIR / art_json)
            else:
                trace_path = str(ROOT_DIR / "outputs" / art_json)

    if not report_path or not os.path.exists(report_path):
        for p in Path(ROOT_DIR / "outputs").rglob(f"*{run_id}*/report.md"):
            report_path = str(p)
            trace_path = str(p.parent / "trace.json")
            break

    print("\n" + "=" * 60)
    print(f"RUN RESULT SUMMARY (Telegram run {run_id}):")
    print(f"Run ID: {run_id}")
    print(f"Elapsed Time: {elapsed:.1f} s")
    print(f"Report Path: {report_path}")
    print(f"Trace Path: {trace_path}")

    # Inspect sources from trace.json
    trace_sources = []
    if trace_path and os.path.exists(trace_path):
        try:
            with open(trace_path, "r", encoding="utf-8") as f:
                tdata = json.load(f)
            t_content = tdata.get("content", {})
            trace_sources = t_content.get("sources", [])
            if not trace_sources:
                for ev in tdata.get("events", []):
                    d = ev.get("data", ev)
                    if d.get("content") == "added_source_url" and d.get("metadata"):
                        trace_sources.append(d["metadata"])
        except Exception as e:
            print(f"Error reading trace.json: {e}")

    print(f"Sources in trace.json count: {len(trace_sources)}")
    for s in trace_sources:
        print(f"  • {s}")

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

        if "> ⚠️ **Warning: Report truncated.**" in text:
            print("TRUNCATION DETECTED in report!")
        else:
            print("Truncation: None (clean completion)")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    asyncio.run(main())
