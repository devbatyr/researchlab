"""Composition of the writer context (wave 2, PW-0.3 / MP-11): tier, type, version, duplicates, budget.

Pure functions shared by scripts/context_metrics.py and the bot (quality.context). A chunk starts with a header line
`Source: <url>` (traces of waves 0-1) or `[n] Source: <url> | Tier: .. | Type: .. [| Version: ..]` (core 0.3.15, where the
chunks of a URL sit under one header; they are split again at their `Title:` lines). n = the number in the header, else
`content.source_map`, else the order of the first appearance of the URL in the run. A paragraph is a line of >= 40
characters; it is a duplicate when its normalised text (lower case, collapsed spaces) occurred earlier in the same context.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Mapping, Optional

from .source_meta import doc_key, host_of, is_old_marker, source_type, tier, version, version_key

DEFAULT_BUDGET = 49152
MIN_PARAGRAPH = 40
HEADER_RE = re.compile(
    r"(?m)^[ \t]*(?:\[(\d+)\] )?Source: ([^\n]+?)((?: \| (?:Tier|Type|Version): [^|\n]*)*)[ \t]*\n(?=(?:Title|Content|Section):)"
)
SUBCHUNK_RE = re.compile(r"(?m)^Title:[^\n]*\n(?=Content:)")
TIERS = ("primary", "secondary", "community", "deny")
TYPES = ("docs", "source", "mailing-list", "forum", "blog", "other")


def parse_chunks(context: str) -> list[dict[str, Any]]:
    """Chunks of one context string: n (from the header, may be None), url, title, text, chars."""
    heads = list(HEADER_RE.finditer(context))
    chunks: list[dict[str, Any]] = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(context)
        body = context[m.end():end]
        n = int(m.group(1)) if m.group(1) else None
        starts = [s.start() for s in SUBCHUNK_RE.finditer(body)] if n else []  # numbered form: one header per URL
        if len(starts) > 1:
            pieces = [body[a:b] for a, b in zip(starts, starts[1:] + [len(body)])]
        else:
            pieces = [body]
        for j, piece in enumerate(pieces):
            title, _, text = piece.partition("\nContent:")
            chunks.append({
                "n": n,
                "url": m.group(2).strip(),
                "title": title.replace("Title:", "", 1).strip(),
                "text": text.strip(),
                "chars": len(piece.rstrip()) + (len(m.group(0).rstrip()) if j == 0 else 0),
            })
    return chunks


def _paragraph_key(line: str) -> Optional[str]:
    norm = " ".join(line.lower().split())
    return norm if len(norm) >= MIN_PARAGRAPH else None


def analyze_context(context: str, profile: dict[str, Any], registry: dict[str, int], source_map: dict[str, str],
                    budget: int = DEFAULT_BUDGET) -> dict[str, Any]:
    chunks = parse_chunks(context)
    by_map = {url: int(n) for n, url in (source_map or {}).items()}
    url_text: dict[str, str] = {}
    for c in chunks:
        url_text[c["url"]] = url_text.get(c["url"], "") + "\n" + c["text"]
    meta_by_url: dict[str, dict[str, Any]] = {}
    for c in chunks:
        u = c["url"]
        if u not in meta_by_url:
            ver = version(u, c["title"])
            meta_by_url[u] = {
                "tier": tier(u, profile), "type": source_type(u, c["title"], url_text[u]),
                "version": ver, "doc_key": doc_key(u), "domain": host_of(u),
            }
    # newest version of every document key in this context (an unversioned or `latest` copy counts as the newest)
    newest: dict[str, tuple] = {}
    for u, m in meta_by_url.items():
        k = version_key(m["version"])
        newest[m["doc_key"]] = max(newest.get(m["doc_key"], k), k)
    seen_paragraphs: set[str] = set()
    out_chunks = []
    dup_count = dup_chars = 0
    for c in chunks:
        u = c["url"]
        m = meta_by_url[u]
        n = c["n"] or by_map.get(u) or registry.setdefault(u, len(registry) + 1)
        stale_rel = version_key(m["version"]) < newest[m["doc_key"]]
        stale = stale_rel or is_old_marker(u, m["version"])
        for line in c["text"].splitlines():
            key = _paragraph_key(line)
            if key is None:
                continue
            if key in seen_paragraphs:
                dup_count += 1
                dup_chars += len(line)
            seen_paragraphs.add(key)
        out_chunks.append({"n": n, "url": u, "domain": m["domain"], "tier": m["tier"], "type": m["type"],
                           "version": m["version"], "doc_key": m["doc_key"], "chars": c["chars"],
                           "stale": stale, "stale_relative": stale_rel})
    total = sum(c["chars"] for c in out_chunks)

    def share(field: str, values: tuple[str, ...]) -> dict[str, float]:
        sums: Counter = Counter()
        for c in out_chunks:
            sums[c[field]] += c["chars"]
        return {v: round(sums[v] / total, 4) if total else 0.0 for v in values}

    per_url = Counter(c["url"] for c in out_chunks)
    order: list[str] = []
    for c in out_chunks:
        if c["url"] not in order:
            order.append(c["url"])
    stale_urls = sorted({c["url"] for c in out_chunks if c["stale"]})
    deny = [c for c in out_chunks if c["tier"] == "deny"]
    return {
        "context_chars": len(context),
        "chunks": len(out_chunks),
        "chunk_chars": total,
        "sources": len(order),
        "primary_share": share("tier", TIERS)["primary"],
        "tier_share": share("tier", TIERS),
        "type_share": share("type", TYPES),
        "deny_chunks": len(deny),
        "deny_chars": sum(c["chars"] for c in deny),
        "stale_chunks": sum(1 for c in out_chunks if c["stale"]),
        "stale_urls": stale_urls,
        "duplicate_paragraphs": dup_count,
        "duplicate_chars": dup_chars,
        "max_chunks_per_url": max(per_url.values(), default=0),
        "at_budget": len(context) >= budget,
        "first10": order[:10],
        "chunk_list": out_chunks,
    }


def summarize(per_context: list[dict[str, Any]]) -> dict[str, Any]:
    """Run-level numbers: counts are sums over the contexts, shares are weighted by chunk characters."""
    total = sum(c["chunk_chars"] for c in per_context)

    def weighted(group: str, key: str) -> float:
        return round(sum(c[group][key] * c["chunk_chars"] for c in per_context) / total, 4) if total else 0.0

    urls: list[str] = []
    for c in per_context:
        for u in (x["url"] for x in c["chunk_list"]):
            if u not in urls:
                urls.append(u)
    return {
        "contexts": len(per_context),
        "sources": len(urls),
        "chunks": sum(c["chunks"] for c in per_context),
        "chunk_chars": total,
        "primary_share": weighted("tier_share", "primary"),
        "tier_share": {t: weighted("tier_share", t) for t in TIERS},
        "type_share": {t: weighted("type_share", t) for t in TYPES},
        "deny_chunks": sum(c["deny_chunks"] for c in per_context),
        "deny_chars": sum(c["deny_chars"] for c in per_context),
        "stale_chunks": sum(c["stale_chunks"] for c in per_context),
        "stale_urls": sorted({u for c in per_context for u in c["stale_urls"]}),
        "duplicate_paragraphs": sum(c["duplicate_paragraphs"] for c in per_context),
        "max_chunks_per_url": max((c["max_chunks_per_url"] for c in per_context), default=0),
        "contexts_at_budget": sum(1 for c in per_context if c["at_budget"]),
        "first10": urls[:10],
    }


def analyze_contexts(contexts: list[str], profile: Mapping[str, Any], source_map: Optional[Mapping[str, str]] = None,
                     budget: int = DEFAULT_BUDGET) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(per-context metrics, run summary) of the contexts of one run (a list: the main context, then one per subtopic)."""
    registry: dict[str, int] = {}
    per = [analyze_context(c, dict(profile), registry, dict(source_map or {}), budget) for c in contexts]
    return per, summarize(per)


def quality_context(summary: Mapping[str, Any], context_stats: Optional[list[Any]] = None) -> dict[str, Any]:
    """The `quality.context` block of a report (YAML frontmatter and runs.quality): composition + what the core cut."""
    out: dict[str, Any] = {
        "sources": summary["sources"],
        "chunks": summary["chunks"],
        "primary_share": summary["primary_share"],
        "tier_share": dict(summary["tier_share"]),
        "type_share": dict(summary["type_share"]),
        "deny_chunks": summary["deny_chunks"],
        "stale_chunks": summary["stale_chunks"],
        "dup_paragraphs": summary["duplicate_paragraphs"],
        "max_chunks_per_url": summary["max_chunks_per_url"],
    }
    dropped: Counter = Counter()
    seen = False
    for st in context_stats or []:
        if isinstance(st, dict) and isinstance(st.get("dropped"), dict):
            seen = True
            for k, v in st["dropped"].items():
                if isinstance(v, int):
                    dropped[k] += v
    if seen:
        out["dropped"] = dict(dropped)
    return out


GAP_KEYS = ("queries", "tavily_requests", "urls", "new_chunks", "new_primary", "skipped_replay", "facts_added", "seconds", "error", "query_texts", "gaps")


def gap_search_summary(context_stats: Optional[list[Any]]) -> Optional[dict[str, Any]]:
    """MP-14: the `quality.gap_search` block from the record the core put into content.context_stats (None when the pass did not run)."""
    found = [st["gap_search"] for st in context_stats or [] if isinstance(st, dict) and isinstance(st.get("gap_search"), dict)]
    if not found:
        return None
    return {k: found[-1].get(k) for k in GAP_KEYS if k in found[-1]}
