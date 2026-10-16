"""MP-11 / MP-21: the context the writer gets - source metadata in headers, newest version, fixed order, whole-chunk budget, dedup.

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 17a) next to researchlab_source_meta.py, which is a
verbatim copy of telegram_bot/app/domain/source_meta.py (a test compares the texts). Pure functions on strings, no network.

Input: the raw context of a research (`Source: <url>\nTitle: ...\nContent: ...` blocks, as ContextCompressor prints them; the
first chunk of every sub-query after the first starts with a space, hence the leading whitespace in the header pattern).
Output: one text where the chunks of a URL sit under one header
    [n] Source: <url> | Tier: <tier> | Type: <type> [| Version: <v> [(old)]]
numbers n are run-wide (registry url -> n), and the statistics of what was cut.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional

try:  # inside the image the module sits next to its package siblings; the tests load it from scripts/core_ext
    from .researchlab_source_meta import doc_key, is_old_marker, source_type, tier, version, version_key
except ImportError:  # pragma: no cover - exercised by the tests
    from researchlab_source_meta import doc_key, is_old_marker, source_type, tier, version, version_key

MIN_PARAGRAPH = 40
MAILING_LIST_NOTE = " (proposal; may differ from the merged API)"  # R-1.2: the model ignored a bare `mailing-list`
TIER_RANK = {"primary": 1, "secondary": 2, "community": 3, "deny": 4}
HEADER_RE = re.compile(
    r"(?m)^[ \t]*(?:\[(\d+)\] )?Source: ([^\n]+?)((?: \| (?:Tier|Type|Version): [^|\n]*)*)[ \t]*\n(?=(?:Title|Content|Section):)"
)


def _is_web(url: str) -> bool:
    return url.startswith(("http://", "https://"))


def _norm(line: str) -> str:
    return " ".join(line.lower().split())


def parse_chunks(context: str) -> tuple[str, list[dict[str, Any]]]:
    """(preamble before the first header, chunks[{url, body, idx}])."""
    heads = list(HEADER_RE.finditer(context))
    if not heads:
        return context, []
    chunks = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(context)
        chunks.append({"url": m.group(2).strip(), "body": context[m.end():end].strip("\n").rstrip(), "idx": i})
    return context[:heads[0].start()].strip(), chunks


def _title_of(body: str) -> str:
    m = re.match(r"Title:([^\n]*)", body)
    return m.group(1).strip() if m else ""


def header_line(n: int, url: str, meta: Optional[Mapping[str, Any]]) -> str:
    if not meta:
        return f"[{n}] Source: {url}"
    parts = f"[{n}] Source: {url} | Tier: {meta['tier']} | Type: {meta['type']}"
    if meta["type"] == "mailing-list":
        parts += MAILING_LIST_NOTE
    if meta.get("version"):
        parts += f" | Version: {meta['version']}" + (" (old)" if meta.get("old") else "")
    return parts


def _stats_side(chunks: list[dict[str, Any]], chars: int) -> dict[str, int]:
    per_url: dict[str, int] = {}
    for c in chunks:
        per_url[c["url"]] = per_url.get(c["url"], 0) + 1
    return {"chunks": len(chunks), "urls": len(per_url), "chars": chars, "max_chunks_per_url": max(per_url.values(), default=0)}


def _count_paragraph_duplicates(chunks: list[dict[str, Any]]) -> int:
    seen: set[str] = set()
    dups = 0
    for c in chunks:
        for line in c["body"].splitlines():
            if line.startswith("Title:"):
                continue
            key = _norm(line)
            if len(key) >= MIN_PARAGRAPH:
                dups += key in seen
                seen.add(key)
    return dups


def build_context(context: Any, profile: Optional[Mapping[str, Any]], registry: dict[str, int], budget_chars: int,
                  max_per_source: int = 4, label: str = "", kind: str = "",
                  type_registry: Optional[dict[str, str]] = None) -> dict[str, Any]:
    """Returns {"text", "stats", "dropped_old_versions", "built"}; built=False when the context has no source headers (text = input).

    type_registry (url -> type) lives as long as the run: the type of a URL is decided once, from its title and the text of its
    chunks in the first context where it appears, and is the same in every later context of the run (R-1.1).
    """
    if isinstance(context, (list, tuple)):
        context = "\n\n".join(str(c) for c in context if c)
    if not isinstance(context, str):
        return {"text": context, "stats": None, "dropped_old_versions": [], "built": False}
    preamble, chunks = parse_chunks(context)
    if not chunks:
        text = context[:budget_chars] if budget_chars and len(context) > budget_chars else context
        return {"text": text, "stats": None, "dropped_old_versions": [], "built": False}

    before = _stats_side(chunks, len(context))
    before["dup_paragraphs"] = _count_paragraph_duplicates(chunks)

    # per-URL metadata, decided once from the title and the text of all chunks of the page
    by_url: dict[str, list[dict[str, Any]]] = {}
    for c in chunks:
        by_url.setdefault(c["url"], []).append(c)
    meta: dict[str, dict[str, Any]] = {}
    for url, items in by_url.items():
        if not _is_web(url):
            meta[url] = {"local": True, "doc_key": url, "version": None, "tier": "local", "type": "local", "old": False}
            continue
        title = _title_of(items[0]["body"])
        ver = version(url, title)
        if type_registry is not None and url in type_registry:
            utype = type_registry[url]
        else:
            utype = source_type(url, title, "\n".join(i["body"] for i in items))
            if type_registry is not None:
                type_registry[url] = utype
        meta[url] = {"local": False, "tier": tier(url, profile), "type": utype,
                     "version": ver, "old": is_old_marker(url, ver), "doc_key": doc_key(url)}

    def rank(url: str) -> int:
        return 0 if meta[url]["local"] else TIER_RANK[meta[url]["tier"]]

    # 1. only the newest version of a document (unversioned and latest/stable/current count as the newest)
    newest: dict[str, tuple] = {}
    for url, m in meta.items():
        if not m["local"]:
            newest[m["doc_key"]] = max(newest.get(m["doc_key"], (float("-inf"),)), version_key(m["version"]))
    kept_by_key: dict[str, str] = {}
    dropped_old: list[dict[str, Any]] = []
    stale_urls: set[str] = set()
    for url in sorted(meta, key=lambda u: (rank(u), u)):
        m = meta[url]
        if m["local"]:
            continue
        if version_key(m["version"]) == newest[m["doc_key"]]:
            kept_by_key.setdefault(m["doc_key"], url)
    for url, m in meta.items():
        # an explicit old marker (DPDK < 17, PostgreSQL < 14) goes out always (R-1.3); kept_url is null without a newer copy
        if not m["local"] and (m["old"] or version_key(m["version"]) < newest[m["doc_key"]]):
            stale_urls.add(url)
            dropped_old.append({"url": url, "version": m["version"], "kept_url": kept_by_key.get(m["doc_key"]) if kept_by_key.get(m["doc_key"]) != url else None})
    kept = [c for c in chunks if c["url"] not in stale_urls]
    dropped_old_chunks = len(chunks) - len(kept)

    # 2. fixed order: tier, newer version first, then URL and the position inside the page (no similarity is carried by the chunks)
    kept.sort(key=lambda c: (c["idx"],))
    kept.sort(key=lambda c: c["url"])
    kept.sort(key=lambda c: version_key(meta[c["url"]]["version"]), reverse=True)
    kept.sort(key=lambda c: rank(c["url"]))

    # 3. identical chunk text once
    seen_text: set[str] = set()
    unique = []
    for c in kept:
        key = _norm(c["body"])
        if key in seen_text:
            continue
        seen_text.add(key)
        unique.append(c)
    dup_chunks = len(kept) - len(unique)

    # 4. at most K chunks per URL (in page order)
    per_url_count: dict[str, int] = {}
    limited = []
    for c in unique:
        per_url_count[c["url"]] = per_url_count.get(c["url"], 0) + 1
        if not max_per_source or per_url_count[c["url"]] <= max_per_source:
            limited.append(c)
    dropped_k = len(unique) - len(limited)

    # 5. repeated paragraphs (>= 40 chars, normalised): the second and later copies are cut; a chunk left empty goes
    seen_par: set[str] = set()
    cut_pars = cut_par_chars = 0
    cleaned = []
    for c in limited:
        out_lines = []
        for line in c["body"].splitlines():
            key = _norm(line)
            if not line.startswith("Title:") and len(key) >= MIN_PARAGRAPH:
                if key in seen_par:
                    cut_pars += 1
                    cut_par_chars += len(line)
                    continue
                seen_par.add(key)
            out_lines.append(line)
        body = "\n".join(out_lines).strip("\n")
        if len(re.sub(r"(?m)^(?:Title|Content|Section):", "", body).strip()) >= MIN_PARAGRAPH:
            cleaned.append({**c, "body": body})
    dropped_empty = len(limited) - len(cleaned)

    # 6. whole chunks up to the budget (a header is paid once per URL, chunks of a URL are joined by a newline)
    selected: list[dict[str, Any]] = []
    used = 0
    header_for_len = lambda u: len(header_line(10 ** 4, u, None if meta[u]["local"] else meta[u])) + 1  # noqa: E731
    seen_urls: set[str] = set()
    over_budget = 0
    for i, c in enumerate(cleaned):
        cost = len(c["body"]) + 1 + (0 if c["url"] in seen_urls else header_for_len(c["url"]) + 2)
        if selected and budget_chars and used + cost > budget_chars:
            over_budget = len(cleaned) - i
            break
        selected.append(c)
        seen_urls.add(c["url"])
        used += cost

    # 7. group by URL in order of first appearance and number
    order: list[str] = []
    groups: dict[str, list[str]] = {}
    for c in selected:
        if c["url"] not in groups:
            order.append(c["url"])
            groups[c["url"]] = []
        groups[c["url"]].append(c["body"])
    parts = [preamble] if preamble else []
    for url in order:
        n = registry.setdefault(url, len(registry) + 1)
        parts.append(header_line(n, url, None if meta[url]["local"] else meta[url]) + "\n" + "\n".join(groups[url]))
    text = "\n\n".join(parts)

    after = _stats_side(selected, len(text))
    after["dup_paragraphs"] = _count_paragraph_duplicates(selected)
    stats = {
        "label": label, "kind": kind, "budget_chars": budget_chars, "max_chunks_per_source": max_per_source,
        "before": before, "after": after,
        "dropped": {"old_versions": dropped_old_chunks, "duplicate_chunks": dup_chunks, "per_source_limit": dropped_k,
                    "duplicate_paragraphs": cut_pars, "empty_after_dedup": dropped_empty, "budget": over_budget},
        "duplicate_paragraph_chars": cut_par_chars,
    }
    return {"text": text, "stats": stats, "dropped_old_versions": dropped_old, "built": True}
