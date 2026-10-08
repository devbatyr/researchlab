#!/usr/bin/env python3
"""Historical outputs importer: scans outputs/ directory and populates the PostgreSQL runs table.

Usage:
    python scripts/import_outputs.py [--outputs-dir outputs] [--db-url postgresql://...]
"""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import re
import sys
from typing import Any, Dict, List, Optional

# Ensure telegram_bot or current app is in sys.path
_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_tg_bot = os.path.join(_parent, "telegram_bot")
if os.path.isdir(_tg_bot):
    sys.path.insert(0, _tg_bot)
else:
    sys.path.insert(0, _parent)

from sqlalchemy import delete

from app.config import get_settings
from app.domain.models import RunRecord
from app.services.store import RunORM, StoreService

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("import-outputs")


def parse_trace(trace_path: str) -> Dict[str, Any]:
    sources: List[str] = []
    start_ts: Optional[datetime] = None
    finish_ts: Optional[datetime] = None
    query: Optional[str] = None
    has_subtopics: bool = False

    try:
        with open(trace_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        events = data.get("events", [])
        if "timestamp" in data:
            try:
                start_ts = datetime.fromisoformat(data["timestamp"]).replace(tzinfo=timezone.utc)
            except Exception:
                pass

        for ev in events:
            ts_str = ev.get("timestamp")
            if ts_str:
                try:
                    dt = datetime.fromisoformat(ts_str).replace(tzinfo=timezone.utc)
                    if start_ts is None or dt < start_ts:
                        start_ts = dt
                    if finish_ts is None or dt > finish_ts:
                        finish_ts = dt
                except Exception:
                    pass

            ev_data = ev.get("data", {})
            if isinstance(ev_data, dict):
                ev_type = ev_data.get("type")
                ev_content = ev_data.get("content")
                if ev_content == "subtopics_generated":
                    has_subtopics = True
                if ev_content == "added_source_url":
                    url = ev_data.get("metadata")
                    if not url and isinstance(ev_data.get("output"), str):
                        m_url = re.search(r"https?://[^\s\n]+", ev_data.get("output", ""))
                        if m_url:
                            url = m_url.group(0)
                    if not url and isinstance(ev_data.get("content"), str) and ev_data.get("content").startswith("http"):
                        url = ev_data.get("content")
                    if isinstance(url, str) and url.startswith("http") and url not in sources:
                        sources.append(url)
                elif ev_type == "logs" and ev_content == "starting_research":
                    if query is None:
                        out = ev_data.get("output", "")
                        m = re.search(r"Starting the research task for '([^']+)'", out)
                        if m:
                            query = m.group(1)
    except Exception as e:
        logger.warning(f"Could not parse trace at {trace_path}: {e}")

    return {
        "sources": sources,
        "started_at": start_ts,
        "finished_at": finish_ts,
        "query": query,
        "has_subtopics": has_subtopics,
    }


async def import_outputs(outputs_dir: str, database_url: str, default_user_id: int, force: bool = False) -> None:
    store = StoreService(database_url)
    logger.info(f"Scanning outputs in {outputs_dir}...")

    if not os.path.exists(outputs_dir):
        logger.error(f"Outputs directory {outputs_dir} does not exist!")
        return

    imported = 0
    skipped = 0

    for date_entry in sorted(os.listdir(outputs_dir)):
        date_path = os.path.join(outputs_dir, date_entry)
        if not os.path.isdir(date_path) or not re.match(r"^\d{4}-\d{2}-\d{2}$", date_entry):
            continue

        for task_entry in sorted(os.listdir(date_path)):
            task_path = os.path.join(date_path, task_entry)
            if not os.path.isdir(task_path):
                continue

            rel_folder = f"{date_entry}/{task_entry}"
            m_suffix = re.search(r"_([a-z2-7]{8})$", task_entry)
            if m_suffix:
                run_id = m_suffix.group(1)
            else:
                run_id = hashlib.sha256(rel_folder.encode()).hexdigest()[:8]

            existing = await store.get_run(run_id)
            if existing:
                if not force:
                    skipped += 1
                    continue
                else:
                    async with store.session_factory() as session:
                        await session.execute(delete(RunORM).where(RunORM.run_id == run_id))
                        await session.commit()

            # Check files
            files = os.listdir(task_path)
            report_md_path = os.path.join(task_path, "report.md") if "report.md" in files else None
            trace_json_path = os.path.join(task_path, "trace.json") if "trace.json" in files else None

            report_content = ""
            if report_md_path and os.path.exists(report_md_path):
                try:
                    with open(report_md_path, "r", encoding="utf-8") as f:
                        report_content = f.read()
                except Exception:
                    pass

            trace_info = parse_trace(trace_json_path) if trace_json_path else {}
            query = trace_info.get("query")
            if not query:
                # Infer from folder name
                m = re.match(r"^(\d{2}-\d{2})_(.*)$", task_entry)
                raw_name = m.group(2) if m else task_entry
                run_id_match = re.search(r"_(?:[0-9a-fA-F]{6}|[a-z2-7]{8})$", raw_name)
                readable = raw_name[:run_id_match.start()] if run_id_match else raw_name
                query = readable.replace("_", " ")

            report_type = "detailed_report" if trace_info.get("has_subtopics") else "research_report"
            started_at = trace_info.get("started_at")
            finished_at = trace_info.get("finished_at")
            sources = trace_info.get("sources", [])
            report_chars = len(report_content)

            status = "completed" if report_chars > 100 else "failed"

            artifacts: Dict[str, str] = {}
            for ext in ["md", "pdf", "docx"]:
                fn = f"report.{ext}"
                if fn in files:
                    artifacts[ext] = f"{rel_folder}/{fn}"
            if "trace.json" in files:
                artifacts["json"] = f"{rel_folder}/trace.json"

            created_at = started_at or datetime.now(timezone.utc)

            run_record = RunRecord(
                run_id=run_id,
                user_id=default_user_id,
                chat_id=default_user_id,
                status_msg_id=None,
                request={
                    "query": query,
                    "profile_id": "systems",
                    "report_type": report_type,
                    "tone": "Analytical",
                    "report_source": "web",
                },
                status=status,
                stage=5 if status == "completed" else 6,
                created_at=created_at,
                started_at=started_at,
                finished_at=finished_at,
                sources=sources,
                report_chars=report_chars,
                artifacts=artifacts,
                quality={"passed": status == "completed"},
                error=None if status == "completed" else "Imported past run with missing or empty report",
            )

            await store.create_run(run_record)
            imported += 1
            logger.info(f"Imported run {run_id} ({date_entry}/{task_entry}): [{report_type}] {len(sources)} sources, {report_chars} chars")

    logger.info(f"Import complete! Added/Updated: {imported}, Skipped (already exist): {skipped}")

    medians = await store.get_duration_medians()
    logger.info(f"Calculated duration medians: {medians}")
    await store.close()


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Import historical outputs into PostgreSQL runs table")
    parser.add_argument("--outputs-dir", default=settings.outputs_dir or "./outputs", help="Path to outputs directory")
    parser.add_argument("--db-url", default=settings.database_url or os.environ.get("DATABASE_URL"), help="PostgreSQL connection URL")
    parser.add_argument("--user-id", type=int, default=next(iter(settings.telegram_allowed_user_ids), 212469653), help="Default Telegram user ID")
    parser.add_argument("--force", action="store_true", help="Overwrite existing runs in the database")
    args = parser.parse_args()

    if not args.db_url:
        logger.error("No database URL provided! Pass --db-url or set DATABASE_URL in environment.")
        sys.exit(1)

    asyncio.run(import_outputs(args.outputs_dir, args.db_url, args.user_id, force=args.force))


if __name__ == "__main__":
    main()
