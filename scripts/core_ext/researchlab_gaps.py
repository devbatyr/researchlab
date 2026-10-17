"""MP-14: the second search pass on the gaps of the fact sheet (one iteration).

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 27a). After the fact sheet (MP-30) a gap is an aspect of the topic with no fact, with one fact, or (R-4.3) with no fact from a primary
source (reasons no_facts, one_fact, no_primary, in this order; at most GAP_SEARCH_MAX_QUERIES): for each
gap one query `<subject of the topic> <aspect> <specification | register map | documentation>` is searched, the primary pass first (include_domains =
primary domains of the profile), the open pass only when the primary pass gave no URL; the deny filter, the primary-only filter of the primary
pass and the visited-URL filter are those of the main search. The new pages are scraped and compressed against the gap query as in the main
research; the new chunks go into the context (new primary chunks first, then the MP-21 budget decides), and the fact sheet gets the facts of the
new chunks (call 1 on them alone, numbers of sources are the run's). The writer is called once with the full sheet.

SEARCH_CACHE: `record` writes the gap queries into the same recording (the Tavily wrapper and the URL list), `replay` hands out what is
recorded and an unrecorded query returns no URL without network (counted in `skipped_replay`, once per query).
Pure functions plus one coroutine (`run_gap_search`, never raises).
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

try:
    from .researchlab_context import HEADER_RE
    from .researchlab_facts import max_facts, run_fact_sheet
    from .researchlab_source_meta import tier
except ImportError:  # pragma: no cover - exercised by the tests
    from researchlab_context import HEADER_RE
    from researchlab_facts import max_facts, run_fact_sheet
    from researchlab_source_meta import tier

DEFAULT_MAX_QUERIES = 3
GAP_FACTS_LIMIT = 20  # facts the gap call may add
COUNTER_KEYS = ("chunk_cuts", "cuts_inside_sentence", "chunks_hard_cut", "blocks_split", "raw_fallback", "subtopics_context_chars")


def enabled() -> bool:
    return os.environ.get("GAP_SEARCH_ENABLED", "true").strip().lower() in ("true", "1", "yes")


def max_queries() -> int:
    try:
        return max(0, min(10, int(os.environ.get("GAP_SEARCH_MAX_QUERIES", DEFAULT_MAX_QUERIES))))
    except ValueError:
        return DEFAULT_MAX_QUERIES


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


def tiers_of_numbered(numbered_ctx: str) -> Dict[int, str]:
    """n -> tier of the source, read from the headers `[n] Source: <url> | Tier: <tier> | ...` of the numbered context."""
    out: Dict[int, str] = {}
    for m in HEADER_RE.finditer(numbered_ctx or ""):
        t = re.search(r"\| Tier: ([^|\n]+)", m.group(3) or "")
        if m.group(1) and t:
            out[int(m.group(1))] = t.group(1).strip()
    return out


def aspect_stats(aspects: Sequence[str], facts: Sequence[Mapping[str, Any]], tiers: Optional[Mapping[int, str]] = None) -> List[Tuple[str, int, int]]:
    """[(aspect, facts, facts whose source is of the primary tier)]; a fact belongs to the aspect with the same words (or one containing the other)."""
    keys = [_norm(a) for a in aspects]
    counts = [0] * len(aspects)
    primary = [0] * len(aspects)
    for f in facts:
        k = _norm(str(f.get("aspect") or ""))
        if not k:
            continue
        for i, a in enumerate(keys):
            if a and (a == k or a in k or k in a):
                counts[i] += 1
                try:
                    primary[i] += (tiers or {}).get(int(f.get("source"))) == "primary"
                except (TypeError, ValueError):
                    pass
                break
    return list(zip(aspects, counts, primary))


def select_gaps(aspects: Sequence[str], facts: Sequence[Mapping[str, Any]], limit: Optional[int] = None, tiers: Optional[Mapping[int, str]] = None,
                need_primary: bool = False) -> List[Dict[str, str]]:
    """[{"aspect", "reason"}], at most `limit`: no_facts (no fact), one_fact, then no_primary (two facts or more, none from a primary source;
    only when the profile has primary domains and the tiers of the sources are known). The Coverage status stays "two facts = covered"."""
    limit = max_queries() if limit is None else limit
    stats = aspect_stats(aspects, facts, tiers)
    out = [{"aspect": a, "reason": "no_facts"} for a, n, _ in stats if n == 0]
    out += [{"aspect": a, "reason": "one_fact"} for a, n, _ in stats if n == 1]
    if need_primary and tiers:
        out += [{"aspect": a, "reason": "no_primary"} for a, n, p in stats if n >= 2 and p == 0]
    return out[:limit]


def subject(topic: str) -> str:
    """The part of the topic before the colon (the whole topic when there is none)."""
    return (topic.split(":", 1)[0] if ":" in topic else topic).strip()


def suffix(profile_id: Optional[str]) -> str:
    return "register map" if profile_id == "hardware" else "documentation" if profile_id else "specification"


def build_queries(topic: str, gaps: Sequence[Mapping[str, str]], profile_id: Optional[str] = None) -> List[str]:
    return [" ".join(f"{subject(topic)} {g['aspect']} {suffix(profile_id)}".split()) for g in gaps]


def split_blocks(text: str) -> List[Tuple[str, str]]:
    """[(url, block)]: the chunks `Source: <url>\\nTitle..` of a raw or numbered context, each with its header line."""
    heads = list(HEADER_RE.finditer(text or ""))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out.append((m.group(2).split(" | ")[0].strip(), text[m.start():end].rstrip()))
    return out


def _as_text(context: Any) -> str:
    if isinstance(context, (list, tuple)):
        return "\n\n".join(str(c) for c in context if c)
    return context if isinstance(context, str) else ""


def merge_context(old: Any, new_text: str, profile: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The raw context with the new chunks: new chunks of a primary source go before the old text (the builder keeps the input order inside
    a tier, so they come first in the budget), the other new chunks after it."""
    old_text = _as_text(old)
    blocks = split_blocks(new_text)
    prof = dict(profile) if isinstance(profile, Mapping) else {}
    first = [b for u, b in blocks if tier(u, prof) == "primary"]
    rest = [b for u, b in blocks if tier(u, prof) != "primary"]
    text = "\n\n".join([p for p in (["\n\n".join(first)] if first else []) + [old_text] + (["\n\n".join(rest)] if rest else []) if p])
    return {"text": text, "new_chunks": len(blocks), "new_primary": len(first), "urls": sorted({u for u, _ in blocks})}


def add_chunks_for_sources(context: Any, gap_text: Optional[str]) -> Any:
    """Detailed report: the gap chunks of the sources a subtopic report already has are added to its raw context (the subtopic keeps its own
    sources; the facts of the gap sheet reach it through the same sources)."""
    if not gap_text:
        return context
    text = _as_text(context)
    have = {u for u, _ in split_blocks(text)}
    extra = [b for u, b in split_blocks(gap_text) if u in have and b not in text]
    return text + "\n\n" + "\n\n".join(extra) if extra else context


def blocks_for(numbered_ctx: str, ns: Sequence[int]) -> str:
    """The chunks of the numbered context whose source number is in `ns` (with their header lines)."""
    want = {int(n) for n in ns}
    heads = list(HEADER_RE.finditer(numbered_ctx or ""))
    parts = []
    for i, m in enumerate(heads):
        if m.group(1) and int(m.group(1)) in want:
            parts.append(numbered_ctx[m.start(): heads[i + 1].start() if i + 1 < len(heads) else len(numbered_ctx)].rstrip())
    return "\n\n".join(parts)


def merge_facts(old: Sequence[Dict[str, Any]], new: Sequence[Dict[str, Any]], aspects: Sequence[str], cap: int) -> List[Dict[str, Any]]:
    """old + new without repeats (source and quote), in the order of the aspects, at most `cap`."""
    seen, out = set(), []
    for f in list(old) + list(new):
        key = (f.get("source"), " ".join(str(f.get("quote") or "").lower().split()))
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    keys = [_norm(a) for a in aspects]

    def rank(f: Mapping[str, Any]) -> int:
        k = _norm(str(f.get("aspect") or ""))
        return next((i for i, a in enumerate(keys) if a and k and (a == k or a in k or k in a)), len(keys))

    out.sort(key=rank)
    return out[:cap]


def merge_stats(first: Optional[Dict[str, Any]], second: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Context stats of the build after the gap pass; the counters the first build consumed (chunk cuts ...) are added."""
    if not second or not first:
        return second or first
    out = dict(second)
    for k in COUNTER_KEYS:
        a, b = first.get(k), second.get(k)
        if isinstance(a, int) and isinstance(b, int):
            out[k] = a + b
        elif b is None and a is not None:
            out[k] = a
    out["chunk_cuts_note"] = "sum of the builds before and after the gap search"
    return out


def new_gap_stats(gaps: Sequence[Mapping[str, str]], queries: Sequence[str]) -> Dict[str, Any]:
    return {"enabled": True, "gaps": [dict(g) for g in gaps], "query_texts": list(queries), "queries": len(queries), "tavily_requests": 0, "urls": 0,
            "new_chunks": 0, "new_primary": 0, "skipped_replay": 0, "facts_added": 0, "seconds": 0.0, "error": None}


async def run_gap_search(conductor: Any, queries: Sequence[str], headers: Optional[Mapping[str, Any]], websocket: Any = None) -> Dict[str, Any]:
    """Searches, scrapes and compresses the gap queries one after another. Returns {"text": new raw context, "stats": counters}; never raises."""
    t0 = time.monotonic()
    stats = new_gap_stats([], queries)
    pieces: List[str] = []
    try:
        try:
            from .researchlab_cache import mode as cache_mode, search_recorded, urls_record, urls_recorded, urls_replay
            from .researchlab_search import finish_search
        except ImportError:  # pragma: no cover - exercised by the tests
            from researchlab_cache import mode as cache_mode, search_recorded, urls_record, urls_recorded, urls_replay
            from researchlab_search import finish_search
        r = conductor.researcher
        tiers = headers.get("source_tiers") if isinstance(headers, Mapping) else None
        primary = [d for d in ((tiers or {}).get("primary_domains") or []) if isinstance(d, str)]
        replay = cache_mode() == "replay"
        for q in queries:
            try:
                if replay and not urls_recorded(q):  # a gap query the recording does not have: no network, no URL
                    stats["skipped_replay"] += 1
                    continue
                recorded = urls_replay(q)
                if recorded is not None:
                    new_urls = await conductor._get_new_urls(recorded)
                else:
                    results, skipped, primary_urls = [], False, 0
                    for name, include in ([("primary", primary)] if primary else []) + [("open", [])]:
                        if name == "open" and primary_urls:
                            break  # the open pass only when the primary pass found nothing
                        urls, requests, errors = [], 0, []
                        for retriever_class in r.retrievers:
                            retriever = retriever_class(q, query_domains=include)
                            if replay and not search_recorded(retriever, r.cfg.max_search_results_per_query):
                                skipped = True
                                continue
                            found = await asyncio.to_thread(retriever.search, max_results=r.cfg.max_search_results_per_query)
                            requests += 0 if replay else 1
                            if getattr(retriever, "last_error", None):
                                errors.append(retriever.last_error)
                            urls.extend(x.get("href") for x in found)
                        results.append({"name": name, "include_domains": len(include), "tavily_requests": requests, "urls": urls, "errors": errors})
                        if name == "primary":
                            primary_urls = sum(1 for u in urls if isinstance(u, str) and tier(u, {"primary_domains": primary}) == "primary")
                    finished = finish_search(q, results, headers)
                    finished["stats"]["kind"] = "gap"
                    stats["tavily_requests"] += sum(p["tavily_requests"] for p in finished["stats"]["passes"])
                    stats["skipped_replay"] += 1 if skipped else 0
                    if websocket is not None and hasattr(websocket, "send_json"):
                        try:
                            await websocket.send_json({"search_stats": finished["stats"]})  # adds to content.search_stats.tavily_requests
                        except Exception:
                            pass
                    new_urls = await conductor._get_new_urls(finished["urls"])
                    urls_record(q, new_urls)
                stats["urls"] += len(new_urls)
                if not new_urls:
                    continue
                scraped = await r.scraper_manager.browse_urls(new_urls)
                content = await r.context_manager.get_similar_content_by_query(q, scraped)
                if content:
                    pieces.append(content)
            except Exception as e:  # one query failing does not stop the others
                stats["error"] = stats["error"] or f"{type(e).__name__}: {e}"[:200]
    except Exception as e:
        stats["error"] = f"{type(e).__name__}: {e}"[:200]
    stats["seconds"] = round(time.monotonic() - t0, 1)
    return {"text": "\n\n".join(pieces), "stats": stats}


async def gap_pass(conductor: Any, topic: str, headers: Optional[Mapping[str, Any]], aspects: Sequence[str], facts: Sequence[Mapping[str, Any]],
                   websocket: Any = None, numbered_ctx: str = "") -> Optional[Dict[str, Any]]:
    """The whole search side of the pass: gaps of the sheet -> queries -> search. None when the pass is off or there is nobody to search
    (no conductor); otherwise {"text", "stats", "gaps"} (text is empty when nothing was found)."""
    if not enabled() or conductor is None or max_queries() == 0:
        return None
    tiers_cfg = headers.get("source_tiers") if isinstance(headers, Mapping) else None
    gaps = select_gaps(aspects, facts, tiers=tiers_of_numbered(numbered_ctx), need_primary=bool((tiers_cfg or {}).get("primary_domains")))
    profile_id = headers.get("profile_id") if isinstance(headers, Mapping) else None
    queries = build_queries(topic, gaps, profile_id)
    if not queries:
        return {"text": "", "stats": new_gap_stats(gaps, queries), "gaps": gaps}
    res = await run_gap_search(conductor, queries, headers, websocket)
    res["stats"]["gaps"] = [dict(g) for g in gaps]
    res["gaps"] = gaps
    return res


async def add_facts(old_facts: Sequence[Dict[str, Any]], new_numbered: str, gaps: Sequence[Mapping[str, str]], aspects: Sequence[str], *, model: str,
                    provider: str, query: str, verify_context: Optional[str] = None, chat: Any = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Call 1 on the new chunks alone (aspects: the gaps); (the merged facts, the call's result)."""
    res = await run_fact_sheet(new_numbered, [g["aspect"] for g in gaps], model=model, provider=provider, query=query, kind="gap",
                               verify_context=verify_context, limit=GAP_FACTS_LIMIT, chat=chat)
    return merge_facts(old_facts, res["facts"], aspects, max_facts() + GAP_FACTS_LIMIT), res
