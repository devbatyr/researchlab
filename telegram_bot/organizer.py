import os
import re
import time
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional


def update_catalog(outputs_dir: str):
    catalog_path = os.path.join(outputs_dir, "CATALOG.md")
    entries = []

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
                readable_topic = m.group(2).replace("_", " ")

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


def organize_research_task(query: str, file_paths: Dict[str, str], outputs_dir: str) -> Dict[str, str]:
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H-%M")

    # Clean topic for directory
    clean_topic = re.sub(r"[^\w\s-]", "", query).strip()
    words = clean_topic.split()
    short_topic = "_".join(words[:6]) if words else "Research"
    short_topic = short_topic[:50]

    task_dir = os.path.join(outputs_dir, date_str, f"{time_str}_{short_topic}")
    os.makedirs(task_dir, exist_ok=True)

    organized_files: Dict[str, str] = {}

    # 1. Process files explicitly provided in file_paths
    for ext, rel_p in file_paths.items():
        if not rel_p:
            continue
        base_name = os.path.basename(rel_p)
        src_path = os.path.join(outputs_dir, base_name)
        if os.path.exists(src_path):
            target_name = f"report.{ext}" if ext in ["pdf", "docx", "md"] else f"trace.{ext}"
            dest_path = os.path.join(task_dir, target_name)
            shutil.move(src_path, dest_path)
            organized_files[ext] = dest_path

    # 2. Check for any remaining recently generated files in outputs_dir root
    for fname in os.listdir(outputs_dir):
        fpath = os.path.join(outputs_dir, fname)
        if not os.path.isfile(fpath) or fname.startswith(".") or fname == "CATALOG.md":
            continue
        if time.time() - os.path.getmtime(fpath) < 300:
            ext = os.path.splitext(fname)[1].lower().lstrip(".")
            if ext in ["pdf", "docx", "md", "json"]:
                target_name = f"report.{ext}" if ext in ["pdf", "docx", "md"] else f"trace.{ext}"
                dest_path = os.path.join(task_dir, target_name)
                if not os.path.exists(dest_path):
                    shutil.move(fpath, dest_path)
                    organized_files[ext] = dest_path

    # 3. Rebuild CATALOG.md
    try:
        update_catalog(outputs_dir)
    except Exception as e:
        print(f"Error updating catalog: {e}")

    return organized_files
