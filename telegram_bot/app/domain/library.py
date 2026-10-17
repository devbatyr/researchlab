"""MP-62: the library of primary sources (`my-docs/library/` + `my-docs/library.yaml`, the file is kept by the owner).

library.yaml:
    entries:
      - match: [STM32F4]            # words of the topic that select the entry (any of them)
        files: [st/RM0090.pdf]      # relative to my-docs/library/; a missing file is skipped and listed in `missing`
        version: RM0090

Matching (`topic_matches`): the topic is split into words; a topic word matches a token when the two are equal (case-insensitive), or
when one of them is a prefix of the other and the shorter one is at least 5 characters long. So STM32F4 matches «STM32F4» and
«STM32F407» (family prefix), «STM32» matches STM32F4 (a topic that names only the family), and STM32F4 does not match «STM32H7».

What the report does with the match (`resolve`):
  - report_source web  -> the library files that exist are the documents of the run, and the run goes to hybrid;
  - report_source local or hybrid (or my_docs) -> the library files are added to the documents of the user;
  - no match, or no file present -> the run is as the user chose it (the library only reports `missing`).
The documents of the user are every file of my-docs except the library folder and library.yaml.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import yaml

LIBRARY_DIR = "library"
LIBRARY_FILE = "library.yaml"
MIN_PREFIX = 5
WORD = re.compile(r"[A-Za-z0-9_]+")


@dataclass(frozen=True)
class LibraryEntry:
    match: List[str]
    files: List[str]
    version: str


@dataclass
class LibraryPlan:
    report_source: str
    document_files: Optional[List[str]] = None  # relative to my-docs; None = the run takes no documents
    library: Optional[Dict[str, Any]] = None    # headers.library / quality.library; None when no entry matched
    notes: List[str] = field(default_factory=list)


def load_library(path: str) -> List[LibraryEntry]:
    """The entries of library.yaml; no file -> []; an entry without match or files is skipped."""
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    out: List[LibraryEntry] = []
    for raw in (data.get("entries") or []) if isinstance(data, dict) else []:
        if not isinstance(raw, dict):
            continue
        match = [str(m).strip() for m in (raw.get("match") or []) if str(m).strip()]
        files = [str(x).strip().lstrip("/") for x in (raw.get("files") or []) if str(x).strip()]
        if match and files:
            out.append(LibraryEntry(match=match, files=files, version=str(raw.get("version") or "").strip()))
    return out


def _word_matches(word: str, token: str) -> bool:
    w, t = word.lower(), token.lower()
    if w == t:
        return True
    short, long_ = (w, t) if len(w) <= len(t) else (t, w)
    return len(short) >= MIN_PREFIX and long_.startswith(short)


def topic_matches(topic: str, tokens: List[str]) -> bool:
    words = WORD.findall(topic or "")
    return any(_word_matches(w, t) for w in words for t in tokens)


def matched_entries(topic: str, entries: List[LibraryEntry]) -> List[LibraryEntry]:
    return [e for e in entries if topic_matches(topic, e.match)]


def user_documents(my_docs_dir: str) -> List[str]:
    """Relative paths of the documents of the user: every file of my-docs except the library folder, library.yaml and dot files."""
    out: List[str] = []
    if not os.path.isdir(my_docs_dir):
        return out
    for root, dirs, files in os.walk(my_docs_dir):
        dirs[:] = sorted(d for d in dirs if d != LIBRARY_DIR and not d.startswith("."))
        for name in sorted(files):
            if name.startswith(".") or (root == my_docs_dir and name == LIBRARY_FILE):
                continue
            out.append(os.path.relpath(os.path.join(root, name), my_docs_dir))
    return out


def resolve(topic: str, report_source: str, entries: List[LibraryEntry], my_docs_dir: str) -> LibraryPlan:
    """The plan of a run: the source the core gets, the documents it reads, and the library block of headers / quality.

    The documents of a local or hybrid run are always an explicit list (the user's documents, without the library folder), so the library
    files never reach a run that did not match them."""
    own_source = "local" if report_source == "my_docs" else report_source
    user_docs = user_documents(my_docs_dir) if own_source in ("local", "hybrid") else None
    matches = matched_entries(topic, entries)
    if not matches:
        return LibraryPlan(report_source=own_source, document_files=user_docs)
    present: List[str] = []
    missing: List[str] = []
    for entry in matches:
        for f in entry.files:
            rel = os.path.join(LIBRARY_DIR, f)
            (present if os.path.isfile(os.path.join(my_docs_dir, rel)) else missing).append(rel)
    library: Dict[str, Any] = {
        "version": "; ".join(e.version for e in matches if e.version),
        "files": list(dict.fromkeys(present)),
        "missing": list(dict.fromkeys(missing)),
        "matched": [e.match for e in matches],
    }
    if not present:  # the entry is known, its files are not there yet: the run goes on as the user chose it
        return LibraryPlan(report_source=own_source, document_files=user_docs, library=library, notes=["library: no file present"])
    if own_source == "web":  # the owner's primary sources answer the question: documents only, the run goes to hybrid
        return LibraryPlan(report_source="hybrid", document_files=list(library["files"]), library=library, notes=["library: web -> hybrid"])
    return LibraryPlan(report_source=own_source, document_files=list(dict.fromkeys((user_docs or []) + library["files"])), library=library,
                       notes=["library: added to the documents"])
