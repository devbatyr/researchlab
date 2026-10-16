"""MP-12: two-pass search through the primary domains of the profile, and the deny filter before scraping.

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 18a). Pure functions on strings; the patched
`_search_relevant_source_urls` in skills/researcher.py does the I/O.

Pinned queries (hardware) and aspect queries (MP-13) are searched first with include_domains = the profile's primary_domains
(the Tavily retriever sends `query_domains` as include_domains), then the same query without a limit; the URLs are merged
(primary first, duplicates once); the primary pass keeps only URLs of the primary tier (R-2.1: a vendor forum such as
community.st.com matches the domain but is not primary; it may still come from the open pass). A profile without primary domains, a query that is not pinned/aspect, and a run where the
caller already gave query_domains use a single pass. URLs of the deny list are dropped right after the search.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

try:
    from .researchlab_source_meta import host_matches, host_of, tier
except ImportError:  # pragma: no cover - exercised by the tests
    from researchlab_source_meta import host_matches, host_of, tier


def _tiers(headers: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    t = headers.get("source_tiers") if isinstance(headers, Mapping) else None
    return t if isinstance(t, Mapping) else {}


def two_pass_queries(headers: Optional[Mapping[str, Any]]) -> list[str]:
    h = headers if isinstance(headers, Mapping) else {}
    return [q for q in list(h.get("pinned_subqueries") or []) + list(h.get("aspect_subqueries") or []) if isinstance(q, str)]


def passes_for(query: str, headers: Optional[Mapping[str, Any]], query_domains: Optional[list]) -> list[dict[str, Any]]:
    """[{"name": "primary"|"open"|"single", "include": [domains]}] in the order they run."""
    primary = [d for d in (_tiers(headers).get("primary_domains") or []) if isinstance(d, str)]
    if not query_domains and primary and query in two_pass_queries(headers):
        return [{"name": "primary", "include": primary}, {"name": "open", "include": []}]
    return [{"name": "single", "include": list(query_domains or [])}]


def classify_search_error(exc: BaseException) -> Optional[dict[str, Any]]:
    """R-2.2: the cause of a failed Tavily request: {"status": int | None, "kind": ...}; None for an empty answer (not an error)."""
    if str(exc).startswith("No results found"):
        return None
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is None:
        name = type(exc).__name__.lower()
        kind = "timeout" if "timeout" in name else "network" if "connection" in name else "error"
        return {"status": None, "kind": kind}
    if status in (401, 403):
        kind = "auth"
    elif status == 429:
        kind = "rate_limit"
    elif status in (432, 433):
        kind = "plan_limit"
    elif status >= 500:
        kind = "server"
    else:
        kind = "http"
    return {"status": status, "kind": kind}


def has_sources(context: Any) -> bool:
    """False for an empty research context (nothing found): [], "", whitespace."""
    if isinstance(context, (list, tuple)):
        return any(has_sources(c) for c in context)
    return isinstance(context, str) and bool(context.strip())


def no_sources_message(websocket: Any = None) -> str:
    errors = getattr(websocket, "_researchlab_search_errors", None) or {}
    detail = ", ".join(f"{k}x{v}" for k, v in sorted(errors.items())) if errors else "no search errors recorded"
    try:  # a replay that asked for something the recording does not have
        try:
            from .researchlab_cache import misses
        except ImportError:
            from researchlab_cache import misses
        if misses():
            detail += "; search cache misses: " + ", ".join(misses()[:5])
    except Exception:
        pass
    return f"no_sources: the research found no sources ({detail})"


async def stop_no_sources(websocket: Any = None) -> None:
    """R-2.2: tell the client why the run stops (type == "error", read by the bot) and raise before anything is written."""
    msg = no_sources_message(websocket)
    if websocket is not None and hasattr(websocket, "send_json"):
        try:
            await websocket.send_json({"type": "error", "output": msg})
        except Exception:
            pass
    raise RuntimeError(msg)


def finish_search(query: str, results: list[dict[str, Any]], headers: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """results: [{"name", "include_domains", "tavily_requests", "urls": [..], "errors": [..]}] -> {"urls": merged, "stats": entry}."""
    tiers = _tiers(headers)
    deny = [d for d in (tiers.get("deny_domains") or []) if isinstance(d, str)]
    profile = {k: tiers.get(k) or [] for k in ("primary_domains", "secondary_domains", "deny_domains")}
    merged: list[str] = []
    seen: set[str] = set()
    not_primary: dict[str, int] = {}
    for r in results:
        for u in r["urls"]:
            if not isinstance(u, str) or not u:
                continue
            if r["name"] == "primary" and tier(u, profile) != "primary":  # R-2.1
                not_primary[r["name"]] = not_primary.get(r["name"], 0) + 1
                continue
            if u not in seen:
                seen.add(u)
                merged.append(u)
    kept, denied = [], []
    for u in merged:
        host = host_of(u)
        (denied if any(host_matches(host, d) for d in deny) else kept).append(u)
    stats = {
        "query": query,
        "passes": [{"name": r["name"], "include_domains": r.get("include_domains", 0), "tavily_requests": r["tavily_requests"],
                    "urls": len(r["urls"]), "not_primary": not_primary.get(r["name"], 0)} for r in results],
        "urls_before_deny": len(merged),
        "urls_after_deny": len(kept),
        "denied": sorted({host_of(u) for u in denied}),
        "errors": [{"pass": r["name"], **e} for r in results for e in r.get("errors", [])],
    }
    return {"urls": kept, "stats": stats}
