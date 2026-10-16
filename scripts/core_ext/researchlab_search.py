"""MP-12: two-pass search through the primary domains of the profile, and the deny filter before scraping.

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 18a). Pure functions on strings; the patched
`_search_relevant_source_urls` in skills/researcher.py does the I/O.

Pinned queries (hardware) and aspect queries (MP-13) are searched first with include_domains = the profile's primary_domains
(the Tavily retriever sends `query_domains` as include_domains), then the same query without a limit; the URLs are merged
(primary first, duplicates once). A profile without primary domains, a query that is not pinned/aspect, and a run where the
caller already gave query_domains use a single pass. URLs of the deny list are dropped right after the search.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

try:
    from .researchlab_source_meta import host_matches, host_of
except ImportError:  # pragma: no cover - exercised by the tests
    from researchlab_source_meta import host_matches, host_of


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


def finish_search(query: str, results: list[dict[str, Any]], headers: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """results: [{"name", "include_domains", "tavily_requests", "urls": [..]}] -> {"urls": merged without deny, "stats": entry}."""
    deny = [d for d in (_tiers(headers).get("deny_domains") or []) if isinstance(d, str)]
    merged: list[str] = []
    seen: set[str] = set()
    for r in results:
        for u in r["urls"]:
            if isinstance(u, str) and u and u not in seen:
                seen.add(u)
                merged.append(u)
    kept, denied = [], []
    for u in merged:
        host = host_of(u)
        (denied if any(host_matches(host, d) for d in deny) else kept).append(u)
    stats = {
        "query": query,
        "passes": [{"name": r["name"], "include_domains": r.get("include_domains", 0), "tavily_requests": r["tavily_requests"],
                    "urls": len(r["urls"])} for r in results],
        "urls_before_deny": len(merged),
        "urls_after_deny": len(kept),
        "denied": sorted({host_of(u) for u in denied}),
    }
    return {"urls": kept, "stats": stats}
