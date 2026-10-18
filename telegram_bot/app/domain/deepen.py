"""MP-50: deepening - a child run on one aspect of a finished run (the parent), instead of the old Detailed report.

Pieces (pure; the model call is in services/deepen.py, the I/O of the run in services/runner.py):
  - the callback data of the button: `dp:<parent run_id>:<index of the aspect in quality.deepen>` (never the text; ≤ 64 bytes);
  - the aspects of a finished run when the model could not answer: the rows of `## Coverage` with status partial or not in sources;
  - the child's query: `<query of the parent>: <aspect>`;
  - the snapshot of the parent: its facts (facts.json) and its sources (trace.json `source_map`), written as a Markdown document into
    outputs/deepen/<child run_id>/parent_snapshot.md; the child reads it as a local document (report_source hybrid, MP-61);
  - the chain of runs for /history: a parent, then its children with an indent.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .consistency import find_facts_dir

MAX_ASPECTS = 4
CALLBACK_PREFIX = "dp:"
SNAPSHOT_DIR = "deepen"
SNAPSHOT_NAME = "parent_snapshot.md"
QUOTE_CHARS = 200


def deepen_callback(run_id: str, index: int) -> str:
    data = f"{CALLBACK_PREFIX}{run_id}:{index}"
    if len(data.encode("utf-8")) > 64:
        raise ValueError("callback data above 64 bytes")
    return data


def parse_deepen_callback(data: str) -> Optional[Tuple[str, int]]:
    """(run_id, index) from the callback data, None for any other data."""
    m = re.fullmatch(r"dp:([A-Za-z0-9_-]{1,40}):(\d{1,2})", data or "")
    return (m.group(1), int(m.group(2))) if m else None


def child_query(parent_query: str, aspect: str) -> str:
    return f"{' '.join((parent_query or '').split())}: {' '.join((aspect or '').split())}"


def coverage_fallback(report_md: str) -> List[str]:
    """The aspects of `## Coverage` whose status is partial or not in sources (the first MAX_ASPECTS, in the table order)."""
    body = report_md.split("\n## References", 1)[0]
    m = re.search(r"(?m)^## Coverage\s*$\n(.*?)(?=^## |\Z)", body, re.S)
    if not m:
        return []
    out: List[str] = []
    rows = [ln for ln in m.group(1).split("\n") if ln.strip().startswith("|")]
    for row in rows[2:]:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        status = cells[1].lower()
        if (status == "partial" or status.startswith("not")) and cells[0]:
            out.append(cells[0])
    return out[:MAX_ASPECTS]


def _dedupe(items: Iterable[str]) -> List[str]:
    seen, out = set(), []
    for it in items:
        key = " ".join(str(it).split()).lower()
        if key and key not in seen:
            seen.add(key)
            out.append(" ".join(str(it).split()))
    return out[:MAX_ASPECTS]


def load_parent(outputs_dir: str, run_id: str) -> Optional[Dict[str, Any]]:
    """The parent's folder content the snapshot needs: its facts, its sources (`source_map`) and its report text."""
    folder = find_facts_dir(outputs_dir, run_id)
    if folder is None:
        return None
    facts: List[Dict[str, Any]] = []
    fpath = os.path.join(folder, "facts.json")
    if os.path.isfile(fpath):
        with open(fpath, encoding="utf-8") as f:
            for sheet in json.load(f).get("sheets") or []:
                facts.extend(x for x in (sheet.get("facts") or []) if isinstance(x, dict))
    source_map: Dict[str, str] = {}
    tpath = os.path.join(folder, "trace.json")
    if os.path.isfile(tpath):
        with open(tpath, encoding="utf-8") as f:
            source_map = {str(k): str(v) for k, v in ((json.load(f).get("content") or {}).get("source_map") or {}).items()}
    report = ""
    rpath = os.path.join(folder, "report.md")
    if os.path.isfile(rpath):
        with open(rpath, encoding="utf-8") as f:
            report = f.read()
    return {"folder": folder, "facts": facts, "source_map": source_map, "report": report}


def snapshot_text(parent_query: str, parent_run_id: str, parent: Dict[str, Any]) -> str:
    lines = [f"# Parent run {parent_run_id}", "", f"Topic of the parent: {' '.join(parent_query.split())}", "", "## Facts"]
    for f in parent.get("facts") or []:
        claim = " ".join(str(f.get("claim") or "").split())
        if not claim:
            continue
        value = " ".join(str(f.get("value") or "").split())
        unit = " ".join(str(f.get("unit") or "").split())
        quote = " ".join(str(f.get("quote") or "").split())[:QUOTE_CHARS]
        val = f" = {value}{(' ' + unit) if unit else ''}" if value else ""
        lines.append(f"- {f.get('aspect') or ''}: {claim}{val} (source [{f.get('source')}]) — \"{quote}\"")
    lines += ["", "## Sources"]
    for n in sorted(parent.get("source_map") or {}, key=lambda k: int(k) if str(k).isdigit() else 0):
        lines.append(f"- [{n}] {parent['source_map'][n]}")
    return "\n".join(lines) + "\n"


def parent_topic(report_md: str) -> str:
    m = re.search(r'(?m)^query:\s*"(.*)"\s*$', report_md or "")
    return m.group(1) if m else ""


def write_parent_snapshot(outputs_dir: str, child_run_id: str, parent_run_id: str, parent_query: str = "") -> Optional[str]:
    """Writes the snapshot into outputs/deepen/<child>/ and returns its path relative to the documents folder (`../outputs/...`), the
    way the core reads a document of a run (`headers.document_files`). None when the parent has no folder."""
    parent = load_parent(outputs_dir, parent_run_id)
    if parent is None:
        return None
    folder = os.path.join(outputs_dir, SNAPSHOT_DIR, child_run_id)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, SNAPSHOT_NAME), "w", encoding="utf-8") as f:
        f.write(snapshot_text(parent_query or parent_topic(parent["report"]), parent_run_id, parent))
    return f"../{os.path.basename(os.path.normpath(outputs_dir))}/{SNAPSHOT_DIR}/{child_run_id}/{SNAPSHOT_NAME}"


def chain_order(runs: Sequence[Tuple[str, Optional[str], Any]]) -> List[Tuple[Any, int]]:
    """[(run object, depth)] for a list of (run_id, parent_run_id, object): a parent first, its children under it (depth 1), the order of the
    input kept; a child whose parent is not in the list is shown at depth 0."""
    ids = {rid for rid, _, _ in runs}
    children: Dict[str, List[Tuple[str, Optional[str], Any]]] = {}
    roots: List[Tuple[str, Optional[str], Any]] = []
    for item in runs:
        parent = item[1]
        if parent and parent in ids:
            children.setdefault(parent, []).append(item)
        else:
            roots.append(item)
    out: List[Tuple[Any, int]] = []

    def walk(item: Tuple[str, Optional[str], Any], depth: int, seen: set) -> None:
        if item[0] in seen:
            return
        seen.add(item[0])
        out.append((item[2], depth))
        for child in children.get(item[0], []):
            walk(child, depth + 1, seen)

    seen: set = set()
    for root in roots:
        walk(root, 0, seen)
    for item in runs:  # a cycle in the data: whatever was not reached is shown at depth 0
        if item[0] not in seen:
            walk(item, 0, seen)
    return out
