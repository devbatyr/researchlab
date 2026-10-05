#!/usr/bin/env python3
import os
import re
import sys
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

OUTPUTS_DIR = os.getenv("OUTPUTS_DIR", str(Path(__file__).resolve().parent.parent / "outputs"))


def clean_title(title: str, max_words: int = 6) -> str:
    # Remove task_ prefix or timestamps if present
    title = re.sub(r"^task_\d+_", "", title)
    title = re.sub(r"[^\w\s-]", "", title).strip()
    words = title.split()
    short = "_".join(words[:max_words]) if words else "Research"
    # Ensure reasonable length
    return short[:50]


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
                
            # Check available files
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
            
    # Write CATALOG.md
    with open(catalog_path, "w", encoding="utf-8") as f:
        f.write("# 📚 Каталог исследований Local Autonomous Research Lab\n\n")
        f.write(f"Последнее обновление: `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`\n\n")
        f.write("| Дата и время | Тема исследования | Папка | Доступные форматы |\n")
        f.write("| :--- | :--- | :--- | :--- |\n")
        for e in entries:
            dt = f"{e['date']} {e['time']}".strip()
            f.write(f"| {dt} | **{e['topic']}** | [`{e['folder']}`]({e['folder']}) | {e['formats']} |\n")
        f.write("\n")
    print(f"Catalog updated: {catalog_path} ({len(entries)} entries)")


def organize_flat_outputs(outputs_dir: str):
    Path(outputs_dir).mkdir(parents=True, exist_ok=True)
    
    # Group files by task prefix (e.g. task_1791214719)
    task_groups: Dict[str, List[str]] = {}
    
    for filename in os.listdir(outputs_dir):
        file_path = os.path.join(outputs_dir, filename)
        if not os.path.isfile(file_path):
            continue
        if filename.startswith(".") or filename == "CATALOG.md":
            continue
            
        m = re.match(r"^(task_\d+)(.*)\.(pdf|docx|md|json)$", filename)
        if m:
            task_key = m.group(1)
            task_groups.setdefault(task_key, []).append(filename)
        else:
            # Standalone file without task prefix
            pass
            
    for task_key, files in task_groups.items():
        # Determine timestamp and topic
        m_time = re.match(r"^task_(\d+)", task_key)
        if m_time:
            ts = int(m_time.group(1))
            dt = datetime.fromtimestamp(ts)
        else:
            first_path = os.path.join(outputs_dir, files[0])
            dt = datetime.fromtimestamp(os.path.getmtime(first_path))
            
        date_str = dt.strftime("%Y-%m-%d")
        time_str = dt.strftime("%H-%M")
        
        # Extract topic from filename with longest title part
        raw_topic = ""
        for f in files:
            name_no_ext = os.path.splitext(f)[0]
            topic_part = re.sub(r"^task_\d+_*", "", name_no_ext)
            if len(topic_part) > len(raw_topic):
                raw_topic = topic_part
                
        topic_clean = clean_title(raw_topic) if raw_topic else "Research"
        dest_dir = os.path.join(outputs_dir, date_str, f"{time_str}_{topic_clean}")
        os.makedirs(dest_dir, exist_ok=True)
        
        for f in files:
            src = os.path.join(outputs_dir, f)
            ext = os.path.splitext(f)[1].lower().lstrip(".")
            target_name = f"report.{ext}" if ext in ["pdf", "docx", "md"] else f"trace.{ext}"
            dest = os.path.join(dest_dir, target_name)
            
            # If target already exists, don't overwrite if src is small
            if os.path.exists(dest) and os.path.getsize(dest) > os.path.getsize(src):
                os.remove(src)
            else:
                shutil.move(src, dest)
                print(f"Moved: {f} -> {dest}")
                
    update_catalog(outputs_dir)


if __name__ == "__main__":
    out_dir = sys.argv[1] if len(sys.argv) > 1 else OUTPUTS_DIR
    print(f"Organizing outputs in {out_dir}...")
    organize_flat_outputs(out_dir)
