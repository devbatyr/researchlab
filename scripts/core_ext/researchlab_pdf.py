"""MP-60 (wave 5): big documents of «Моих документах» - sections, chunks with breadcrumbs, selection by the embeddings.

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 4h). Called by the patched `_get_context_from_local_documents`
(patch 4f) when the documents do not fit the budget (case 2). The old way cut a document into pieces of up to 1500 characters, kept a piece
when it was a substring of the search result (the search cut again, so the pieces of 1000-1500 characters were never found) and, when nothing
was found, sent the start of the document (the table of contents). Here:
  - sections: a PDF by its outline (PyMuPDF `get_toc`); a PDF without an outline or a text by its heading lines
    `28.5.1 SPI control register 1 (SPI_CR1)` (number + title on one line); a Markdown file by `#` headings; a text without headings is one
    section (`flat`);
  - chunks of at most CHUNK characters, whole sentences and whole tables / lists / code blocks (researchlab_chunking.split_text); the first
    line of every chunk is the breadcrumb of its section (`RM0090 > 28 Serial peripheral interface > 28.5.1 SPI control register 1 (SPI_CR1)`);
    every chunk has an id: <file>#<section number>#<k>;
  - selection: the embeddings of the document chunks and of each sub-query (the run's embeddings model, nomic-embed-text), by id, not by a
    substring; a chunk is taken when its similarity is at least SIMILARITY_THRESHOLD (MP-22); the best chunks go into the budget whole (MP-21);
    the taken chunks go back into document order;
  - an empty selection is an empty context and `local_docs.empty_selection` = 1: never the start of the document.
Pure functions, plus `local_context` (the one coroutine; the embeddings call runs in a thread).
"""

from __future__ import annotations

import asyncio
import math
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:  # inside the image the module sits next to its package siblings; the tests load it from scripts/core_ext
    from .researchlab_chunking import split_text
except ImportError:  # pragma: no cover - exercised by the tests
    from researchlab_chunking import split_text

CHUNK = 1000
NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([A-Z][^\n]{2,120}?)\s*$")
MD_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
SHOW_IDS = 200  # ids of the selected chunks kept in the stats


def _title(text: str) -> str:
    return " ".join(str(text).split())[:120]


def docs_budget(total_chars: int) -> int:
    """MP-61: the part of the context budget that the documents of a hybrid report may take first (LOCAL_DOCS_BUDGET_SHARE, 0.6);
    the web sources get the rest."""
    try:
        share = float(os.environ.get("LOCAL_DOCS_BUDGET_SHARE", 0.6))
    except ValueError:
        share = 0.6
    return int(total_chars * min(max(share, 0.0), 1.0))


def doc_source(headers: Any, doc_path: str) -> Any:
    """MP-62: what the document loader reads. The bot sends the files of a run in headers.document_files (relative to the documents folder:
    the user's documents and the files of the library); without the list, the whole folder as before."""
    files = headers.get("document_files") if isinstance(headers, dict) else None
    if isinstance(files, list):
        return [os.path.join(doc_path, str(f)) for f in files if isinstance(f, str) and f]
    return doc_path


def threshold() -> float:
    try:
        return float(os.environ.get("SIMILARITY_THRESHOLD", 0.35))
    except ValueError:
        return 0.35


def _section(no: str, parts: List[str], body: str, method: str) -> Dict[str, Any]:
    return {"no": no, "parts": list(parts), "body": body.strip(), "method": method}


def sections_from_toc(toc: Sequence[Sequence[Any]], pages: Sequence[str]) -> List[Dict[str, Any]]:
    """Sections of a PDF outline: toc = [[level, title, page (1-based)], ...], pages = the text of each page.

    A section runs from its page to the page before the next entry; an entry whose next entry starts on the same page has no text
    of its own (the text is taken by the entry that starts the page's content)."""
    entries = [(int(lvl), _title(title), int(pg)) for lvl, title, pg in toc
               if isinstance(lvl, int) and isinstance(pg, int) and 1 <= pg <= len(pages)]
    out: List[Dict[str, Any]] = []
    stack: List[Tuple[int, str]] = []
    for i, (lvl, title, pg) in enumerate(entries):
        while stack and stack[-1][0] >= lvl:
            stack.pop()
        parts = [t for _, t in stack] + [title]
        nxt = entries[i + 1][2] if i + 1 < len(entries) else len(pages) + 1
        body = "\n".join(pages[pg - 1:nxt - 1]) if nxt - 1 > pg - 1 else ""
        m = NUMBERED.match(title)
        out.append(_section(m.group(1) if m else f"s{i + 1}", parts, body, "toc"))
        stack.append((lvl, title))
    return out


def _numbered_stack(stack: List[Tuple[str, str]], no: str) -> List[Tuple[str, str]]:
    """Parents of a numbered heading: the entries whose number is a prefix of `no` (28 is the parent of 28.5.1)."""
    while stack and not no.startswith(stack[-1][0] + "."):
        stack.pop()
    return stack


def sections_from_headings(text: str) -> List[Dict[str, Any]]:
    """Sections by the numbered heading lines of a text (`28.5.1 SPI control register 1 (SPI_CR1)`). The text before the first heading is
    a section of its own (no number, method `headings`). No heading at all -> []."""
    out: List[Dict[str, Any]] = []
    stack: List[Tuple[str, str]] = []
    cur: Optional[Dict[str, Any]] = None
    lines: List[str] = []
    for line in text.split("\n"):
        m = NUMBERED.match(line.strip())
        if m:
            if cur is None:
                if "\n".join(lines).strip():
                    out.append(_section("", [], "\n".join(lines), "headings"))
            else:
                cur["body"] = "\n".join(lines).strip()
                out.append(cur)
            lines = []
            no, title = m.group(1), _title(m.group(2))
            stack = _numbered_stack(stack, no)
            cur = _section(no, [f"{p_no} {p_title}" for p_no, p_title in stack] + [f"{no} {title}"], "", "headings")
            stack.append((no, title))
        else:
            lines.append(line)
    if cur is None:
        return []
    cur["body"] = "\n".join(lines).strip()
    out.append(cur)
    return out


def sections_from_markdown(text: str) -> List[Dict[str, Any]]:
    """Sections by the `#` headings of a Markdown file (the breadcrumb is the chain of the headings above)."""
    out: List[Dict[str, Any]] = []
    stack: List[Tuple[int, str]] = []
    cur: Optional[Dict[str, Any]] = None
    lines: List[str] = []
    for line in text.split("\n"):
        m = MD_HEADING.match(line)
        if m:
            if cur is not None:
                cur["body"] = "\n".join(lines).strip()
                out.append(cur)
            lines = []
            lvl, title = len(m.group(1)), _title(m.group(2))
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            cur = _section("", [t for _, t in stack] + [title], "", "markdown")
            stack.append((lvl, title))
        else:
            lines.append(line)
    if cur is not None:
        cur["body"] = "\n".join(lines).strip()
        out.append(cur)
    return out


def _flat(text: str) -> List[Dict[str, Any]]:
    return [_section("", [], text, "flat")] if text.strip() else []


_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _fit(pieces: Sequence[str], ceiling: int) -> List[str]:
    """A piece above the ceiling (a long table, list or code block that split_text keeps whole) is cut at its lines; a table repeats its
    header (its first line, and the rule line under it when there is one)."""
    out: List[str] = []
    for piece in pieces:
        if len(piece) <= ceiling:
            out.append(piece)
            continue
        lines = piece.split("\n")
        head: List[str] = []
        if lines and lines[0].lstrip().startswith("|"):
            head = lines[:2] if len(lines) > 1 and _RULE.match(lines[1]) else lines[:1]
        body = lines[len(head):]
        cur: List[str] = list(head)
        for line in body:
            if len("\n".join(cur + [line])) > ceiling and len(cur) > len(head):
                out.append("\n".join(cur))
                cur = list(head)
            cur.append(line)
        if len(cur) > len(head):
            out.append("\n".join(cur))
    return out


def chunks_of(file_stem: str, sections: Sequence[Dict[str, Any]], ceiling: int = CHUNK) -> List[Dict[str, Any]]:
    """Chunks of the sections: `Source:` (for the numbering [n]), then the breadcrumb of the section, then the text; the id is
    <file>#<section number>#<k>."""
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for s_idx, sec in enumerate(sections):
        if not sec["body"]:
            continue
        crumb = " > ".join([file_stem] + sec["parts"]) if sec["parts"] else file_stem
        key = sec["no"] or f"s{s_idx + 1}"
        for k, piece in enumerate(_fit(split_text(sec["body"], ceiling), ceiling), 1):
            cid = f"{file_stem}#{key}#{k}"
            if cid in seen:  # a number that repeats in the text: the position of the section keeps the id unique
                cid = f"{file_stem}#{key}@{s_idx + 1}#{k}"
            seen.add(cid)
            # B5-4: each section is a source of its own, `[n] Source: <file> § <section> | Tier: primary | Type: document`
            name = f"{file_stem} § {sec['parts'][-1]}" if sec["parts"] else file_stem
            out.append({"id": cid, "file": file_stem, "section": crumb, "method": sec["method"], "source": name,
                        "text": f"Source: {name} | Tier: primary | Type: document\nSection: {crumb}\n{piece}"})
    for order, c in enumerate(out):
        c["order"] = order
    return out


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def select(chunks: Sequence[Dict[str, Any]], query_vecs: Sequence[Sequence[float]], chunk_vecs: Sequence[Sequence[float]],
           limit: float, budget_chars: int) -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
    """(chunks taken, best first by similarity; best similarity by chunk id). A chunk is taken when some query has similarity >= limit;
    the best chunks go into the budget whole; the first chunk that does not fit ends the list (the rest of the document is cut)."""
    best: Dict[str, float] = {}
    for qv in query_vecs:
        for c, cv in zip(chunks, chunk_vecs):
            s = cosine(qv, cv)
            if s >= limit and s > best.get(c["id"], -1.0):
                best[c["id"]] = s
    ranked = sorted((c for c in chunks if c["id"] in best), key=lambda c: -best[c["id"]])
    kept: List[Dict[str, Any]] = []
    used = 0
    for c in ranked:
        cost = len(c["text"]) + 2
        if used + cost > budget_chars and kept:
            break
        kept.append(c)
        used += cost
    return kept, best


def read_pdf(path: str) -> Tuple[List[List[Any]], List[str]]:
    """(outline, the text of each page) by PyMuPDF; the import is here so that the pure functions load without it."""
    import fitz  # PyMuPDF, inside the image only

    doc = fitz.open(path)
    try:
        toc = [[int(lvl), str(title), int(pg)] for lvl, title, pg in doc.get_toc()]
        pages = [page.get_text() for page in doc]
    finally:
        doc.close()
    return toc, pages


def sections_of_file(path: str, text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """(method, sections) of a file: a PDF by its outline or headings, a text by its Markdown headings, numbered headings or the whole text."""
    if path.lower().endswith(".pdf"):
        toc, pages = read_pdf(path)
        if toc:
            return "toc", sections_from_toc(toc, pages)
        return "headings", sections_from_headings("\n".join(pages)) or _flat("\n".join(pages))
    if re.search(r"(?m)^#{1,6}\s", text or ""):
        return "markdown", sections_from_markdown(text)
    if re.search(r"(?m)^\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+[A-Z]", text or ""):
        secs = sections_from_headings(text)
        if secs:
            return "headings", secs
    return "flat", _flat(text or "")


def group_documents(document_data: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """[{"file", "path", "text"}] - one entry per file; the text of a file is its page texts in order."""
    files: Dict[str, Dict[str, Any]] = {}
    for d in document_data:
        key = d.get("path") or d.get("url") or "doc"
        f = files.setdefault(key, {"file": os.path.splitext(os.path.basename(str(d.get("url") or key)))[0], "path": d.get("path"), "text": []})
        f["text"].append(d.get("raw_content") or "")
    return [{"file": f["file"], "path": f["path"], "text": "\n".join(f["text"])} for f in files.values()]


async def local_context(document_data: Sequence[Dict[str, Any]], sub_queries: Sequence[str], embeddings: Any, budget_chars: int,
                        limit: Optional[float] = None) -> Tuple[str, Dict[str, Any]]:
    """(the context text, the `local_docs` stats). `embeddings` has embed_query / embed_documents (the run's model)."""
    limit = threshold() if limit is None else limit
    stats: Dict[str, Any] = {"files": 0, "sections": 0, "chunks": 0, "selected": 0, "selected_ids": [], "empty_selection": 0,
                             "method": "", "threshold": limit, "budget_chars": budget_chars, "queries": len(sub_queries), "per_file": []}
    chunks: List[Dict[str, Any]] = []
    for f in group_documents(document_data):
        if f["path"] and str(f["path"]).lower().endswith(".pdf") and os.path.exists(str(f["path"])):
            method, secs = await asyncio.to_thread(sections_of_file, str(f["path"]), "")
        else:
            method, secs = sections_of_file(str(f["file"]), f["text"])
        fc = chunks_of(f["file"], secs)
        chunks.extend(fc)
        stats["files"] += 1
        stats["sections"] += len(secs)
        stats["per_file"].append({"file": f["file"], "method": method, "sections": len(secs), "chunks": len(fc)})
    for i, c in enumerate(chunks):
        c["order"] = i
    stats["chunks"] = len(chunks)
    stats["method"] = _one_method(stats["per_file"])
    if not chunks or not sub_queries:
        stats["empty_selection"] = 1 if chunks else 0
        return "", stats
    query_vecs = await asyncio.to_thread(lambda: [embeddings.embed_query(q) for q in sub_queries])
    chunk_vecs = await asyncio.to_thread(lambda: embeddings.embed_documents([c["text"] for c in chunks]))
    kept, sims = select(chunks, query_vecs, chunk_vecs, limit, budget_chars)
    stats["selected"] = len(kept)
    stats["selected_ids"] = [c["id"] for c in kept][:SHOW_IDS]
    stats["selected_best"] = [round(sims[c["id"]], 3) for c in kept][:SHOW_IDS]
    if not kept:
        stats["empty_selection"] = 1
        return "", stats
    return "\n\n".join(c["text"] for c in kept), stats


def _one_method(per_file: Sequence[Dict[str, Any]]) -> str:
    methods = {f["method"] for f in per_file}
    if not methods:
        return ""
    return methods.pop() if len(methods) == 1 else "mixed"
