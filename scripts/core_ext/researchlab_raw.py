"""2.1-g: Tavily `raw_content` as the fallback text of a page the scraper could not read.

The search asks for `include_raw_content` (TAVILY_RAW_FALLBACK=markdown|text; off by default in the module, the ConfigMap sets it); the
texts are kept by URL for the run. When `Scraper.extract_data_from_url` ends with no text (the scraper returned < 100 characters, failed
or timed out), the stored text takes its place and the use is recorded: host and reason, in context_stats.raw_fallback.
A replay (SEARCH_CACHE=replay) has no raw_content in the recording, so the store stays empty and nothing changes.
"""

from __future__ import annotations

import os
import threading
from typing import Any
from urllib.parse import urlparse

RAW_MAX_CHARS = 150000  # as the PDF cap
MIN_CHARS = 100  # as the scraper's own "content too short" limit
MAX_PAGES = 500

_lock = threading.Lock()
_raw: dict[str, str] = {}
_used: list[dict[str, Any]] = []


def raw_mode() -> Any:
    """Value of `include_raw_content` for the Tavily request: "markdown", "text" or False."""
    v = os.environ.get("TAVILY_RAW_FALLBACK", "off").strip().lower()
    return v if v in ("markdown", "text") else False


def remember(results: Any) -> None:
    """Keep the raw_content of Tavily results (a list of {url, raw_content, ...})."""
    if not isinstance(results, list):
        return
    with _lock:
        for obj in results:
            url = obj.get("url") if isinstance(obj, dict) else None
            raw = obj.get("raw_content") if isinstance(obj, dict) else None
            if isinstance(url, str) and isinstance(raw, str) and len(raw.strip()) >= MIN_CHARS:
                if len(_raw) >= MAX_PAGES:
                    _raw.pop(next(iter(_raw)))
                _raw[url] = raw.strip()[:RAW_MAX_CHARS]


def raw_for(url: str) -> str:
    """The kept raw text of a URL ('' if none): search.json of a recording stores it (SEARCH_CACHE=record)."""
    with _lock:
        return _raw.get(url, "")


def take_fallbacks() -> list[dict[str, Any]]:
    """Fallbacks used since the last call (the context is built after the scraping of its sub-queries)."""
    with _lock:
        out = list(_used)
        _used.clear()
    return out


def wrap_raw_fallback(orig):
    async def extract(self, link, session):
        res = await orig(self, link, session)
        if isinstance(res, dict) and res.get("raw_content") is None:
            with _lock:
                text = _raw.get(link)
                if text:
                    _used.append({"host": urlparse(link).netloc.lower(), "url": link, "reason": "scraper_empty", "chars": len(text)})
            if text:
                return {**res, "raw_content": text}
        return res

    return extract
