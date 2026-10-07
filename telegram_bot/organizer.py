import os
import re
import shutil
import uuid
import logging
import urllib.parse
from datetime import datetime
from typing import Dict, Optional

logger = logging.getLogger("researchlab-organizer")


def update_catalog(outputs_dir: str) -> None:
    catalog_path = os.path.join(outputs_dir, "CATALOG.md")
    entries = []

    if not os.path.exists(outputs_dir):
        return

    # Scan YYYY-MM-DD directories
    for date_entry in sorted(os.listdir(outputs_dir), reverse=True):
        date_path = os.path.join(outputs_dir, date_entry)
        if not os.path.isdir(date_path) or not re.match(r"^\d{4}-\d{2}-\d{2}$", date_entry):
            continue

        for task_entry in sorted(os.listdir(date_path), reverse=True):
            task_path = os.path.join(date_path, task_entry)
            if not os.path.isdir(task_path):
                continue

            time_prefix = ""
            readable_topic = task_entry
            m = re.match(r"^(\d{2}-\d{2})_(.*)$", task_entry)
            if m:
                time_prefix = m.group(1).replace("-", ":")
                raw_name = m.group(2)
                # Strip trailing 6-char hex run_id if present
                run_id_match = re.search(r"_[0-9a-fA-F]{6}$", raw_name)
                if run_id_match:
                    readable_topic = raw_name[:run_id_match.start()].replace("_", " ")
                else:
                    readable_topic = raw_name.replace("_", " ")

            files = os.listdir(task_path)
            has_pdf = "report.pdf" in files
            has_docx = "report.docx" in files
            has_md = "report.md" in files
            has_json = "trace.json" in files

            formats = []
            rel_folder = f"{date_entry}/{task_entry}"
            if has_pdf:
                formats.append(f"[PDF]({rel_folder}/report.pdf)")
            if has_docx:
                formats.append(f"[DOCX]({rel_folder}/report.docx)")
            if has_md:
                formats.append(f"[MD]({rel_folder}/report.md)")
            if has_json:
                formats.append(f"[JSON]({rel_folder}/trace.json)")

            entries.append({
                "date": date_entry,
                "time": time_prefix,
                "topic": readable_topic,
                "folder": rel_folder,
                "formats": ", ".join(formats) if formats else "—"
            })

    with open(catalog_path, "w", encoding="utf-8") as f:
        f.write("# 📚 Каталог исследований Local Autonomous Research Lab\n\n")
        f.write(f"Последнее обновление: `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`\n\n")
        f.write("| Дата и время | Тема исследования | Папка | Доступные форматы |\n")
        f.write("| :--- | :--- | :--- | :--- |\n")
        for e in entries:
            dt = f"{e['date']} {e['time']}".strip()
            f.write(f"| {dt} | **{e['topic']}** | [`{e['folder']}`]({e['folder']}) | {e['formats']} |\n")
        f.write("\n")


def organize_research_task(
    query: str,
    file_paths: Dict[str, str],
    outputs_dir: str,
    run_id: Optional[str] = None
) -> Dict[str, str]:
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H-%M")

    # Clean topic for directory
    clean_topic = re.sub(r"[^\w\s-]", "", query).strip()
    words = clean_topic.split()
    short_topic = "_".join(words[:6]) if words else "Research"
    short_topic = short_topic[:50]

    # Generate 6-char run id if not provided
    rid = (run_id[:6] if run_id else uuid.uuid4().hex[:6])

    task_dir = os.path.join(outputs_dir, date_str, f"{time_str}_{short_topic}_{rid}")
    os.makedirs(task_dir, exist_ok=True)

    organized_files: Dict[str, str] = {}

    # 1. Process files explicitly provided in file_paths
    for ext, rel_p in file_paths.items():
        if not rel_p:
            continue
        unquoted_p = urllib.parse.unquote(rel_p)
        base_name = os.path.basename(unquoted_p)
        src_path = os.path.join(outputs_dir, base_name)
        if not os.path.exists(src_path):
            raw_base = os.path.basename(rel_p)
            raw_src = os.path.join(outputs_dir, raw_base)
            if os.path.exists(raw_src):
                src_path = raw_src

        if os.path.exists(src_path):
            target_name = f"report.{ext}" if ext in ["pdf", "docx", "md"] else f"trace.{ext}"
            dest_path = os.path.join(task_dir, target_name)
            if os.path.exists(dest_path):
                logger.error(f"Destination file already exists: {dest_path}. Skipping to avoid overwrite.")
            else:
                shutil.move(src_path, dest_path)
                organized_files[ext] = dest_path

    # Step 2 (scanning recent files by mtime) removed intentionally to prevent race conditions (D4)

    # 3. Rebuild CATALOG.md
    try:
        update_catalog(outputs_dir)
    except Exception as e:
        logger.error(f"Error updating catalog: {e}")

    return organized_files
