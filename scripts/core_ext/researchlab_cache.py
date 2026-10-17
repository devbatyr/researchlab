"""SEARCH_CACHE=off|record|replay: record a live run's search and downloads, replay them without Tavily and the web (wave 2, §11).

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 21a). The mode is the env SEARCH_CACHE (default off). Layout of a
recording, outputs/search_cache/<run_id>/ (SEARCH_CACHE_DIR changes the root; <run_id> is the bot's run id, passed in the payload
headers as `run_id`; a replay names the recording with the payload header `search_replay`, or the env SEARCH_REPLAY_RUN):

  meta.json       mode, run_id, task, created
  search.json     {key: {"query", "include_domains", "calls": [{"results": [...], "error": {...}|null}, ...]}}   Tavily answers
  subqueries.json {key: {"query", "parent_query", "report_type", "calls": [[sub-query, ...], ...]}}              planner output
  subtopics.json  {key: {"task", "calls": [{"subtopics": [{"task": ...}]}, ...]}}                                detailed report
  urls.json       {key: {"query", "calls": [[url, ...], ...]}}   the URLs a sub-query got to scrape (after the shuffle and the visited filter)
  pages/<md5(url)>.json     {"url", "status", "headers", "encoding", "content_b64"} or {"url", "error": {"kind", "message"}}
  results/<md5(url)>.json   {"url", "raw_content", "image_urls", "title"} for the scrapers that do not go through the session (arxiv)

Keys: search = sha1 of (query, include_domains, depth, max_results, topic); sub-queries = sha1 of (query, parent_query, report_type);
subtopics = sha1 of (task). A key that was called several times keeps every answer in call order; a replay hands them out in the same
order (the last one again when it is asked more often). A miss in replay raises CacheMiss with the key - it never goes to the network;
callers that swallow exceptions leave the miss in the list `misses()`, which the `no_sources` message names.
What is not recorded and runs live in a replay: the LLM calls (writer, sections, conclusion), the embeddings (Ollama), the context build.
One run at a time: the state is module-wide (MAX_CONCURRENT_RUNS is 1).
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

try:  # inside the image the module sits next to its package siblings; the tests load it from scripts/core_ext
    from . import researchlab_raw as _raw
except ImportError:  # pragma: no cover - exercised by the tests
    import researchlab_raw as _raw  # type: ignore[no-redef]

MODES = ("off", "record", "replay")
MAX_PAGE_BYTES = 40 * 1024 * 1024  # a page larger than this is recorded as an error, not stored

_lock = threading.RLock()
_STATE: dict[str, Any] = {"mode": "off", "dir": None, "calls": {}, "session_urls": set(), "misses": [], "data": {}}


class CacheError(RuntimeError):
    """The cache cannot be used (replay without a recording)."""


class CacheMiss(RuntimeError):
    """Replay asked for something that was not recorded; the message names the kind and the key."""


# ---- keys and files --------------------------------------------------------------------------------------------------------


def _sha(*parts: Any) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def search_key(query: str, include_domains: Any, depth: str, max_results: Any, topic: Any) -> str:
    return _sha("search", query, sorted(include_domains) if include_domains else None, depth, max_results, topic)


def subqueries_key(query: str, parent_query: Any, report_type: Any) -> str:
    return _sha("subqueries", query, parent_query or None, report_type)


def urls_key(query: str) -> str:
    return _sha("urls", query)


def subtopics_key(task: str) -> str:
    return _sha("subtopics", task)


def _url_name(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()


def mode() -> str:
    return _STATE["mode"]


def misses() -> list[str]:
    return list(_STATE["misses"])


def _env_mode() -> str:
    m = os.environ.get("SEARCH_CACHE", "off").strip().lower()
    return m if m in MODES else "off"


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _table(name: str) -> dict:
    """search / subqueries / subtopics table of the current recording (loaded once; in record mode it grows and is written back)."""
    data = _STATE["data"]
    if name not in data:
        data[name] = (_read(Path(_STATE["dir"]) / f"{name}.json") or {}) if _STATE["mode"] == "replay" else {}
    return data[name]


def _flush(name: str) -> None:
    _write(Path(_STATE["dir"]) / f"{name}.json", _STATE["data"][name])


def _record_call(name: str, key: str, header: dict, call: Any) -> None:
    with _lock:
        entry = _table(name).setdefault(key, {**header, "calls": []})
        entry["calls"].append(call)
        _flush(name)


def _replay_call(name: str, key: str) -> Any:
    with _lock:
        entry = _table(name).get(key)
        if not entry or not entry["calls"]:
            _STATE["misses"].append(f"{name}:{key}")
            raise CacheMiss(f"search cache miss: {name} key {key} (recording {_STATE['dir']})")
        n = _STATE["calls"].get((name, key), 0)
        _STATE["calls"][(name, key)] = n + 1
        return copy.deepcopy(entry["calls"][min(n, len(entry["calls"]) - 1)])


# ---- run start -------------------------------------------------------------------------------------------------------------


def configure(mode_: str, directory: Optional[str]) -> None:
    """Set the state directly (start_run and the tests)."""
    _STATE.update(mode=mode_, dir=directory, calls={}, session_urls=set(), misses=[], data={})


async def start_run(headers: Optional[dict], task: str = "", websocket: Any = None) -> None:
    """Called once per run by `run_agent`: choose the recording by the env mode and the payload headers."""
    headers = headers if isinstance(headers, dict) else {}
    m = _env_mode()
    root = Path(os.environ.get("SEARCH_CACHE_DIR", "outputs/search_cache"))
    try:
        if m == "record":
            run_id = str(headers.get("run_id") or time.strftime("rec%Y%m%d%H%M%S"))
            configure("record", str(root / run_id))
            _write(root / run_id / "meta.json", {"mode": "record", "run_id": run_id, "task": task, "created": time.strftime("%Y-%m-%dT%H:%M:%S")})
        elif m == "replay":
            rid = headers.get("search_replay") or os.environ.get("SEARCH_REPLAY_RUN")
            if not rid:
                raise CacheError("search cache: replay needs a recording id (payload headers.search_replay or env SEARCH_REPLAY_RUN)")
            if not (root / str(rid)).is_dir():
                raise CacheError(f"search cache: no recording {root / str(rid)}")
            configure("replay", str(root / str(rid)))
        else:
            configure("off", None)
    except CacheError as e:
        if websocket is not None and hasattr(websocket, "send_json"):
            try:
                await websocket.send_json({"type": "error", "output": str(e)})
            except Exception:
                pass
        raise


# ---- Tavily search ---------------------------------------------------------------------------------------------------------


def wrap_tavily_search(orig):
    """TavilySearch.search with record / replay; `last_error` is kept (recorded and replayed)."""

    def search(self, max_results: int = 10):
        m = _STATE["mode"]
        if m == "off":
            return orig(self, max_results)
        key = search_key(self.query, self.query_domains, "basic", max_results, self.topic)
        if m == "replay":
            call = _replay_call("search", key)
            self.last_error = call.get("error")
            # R-2.1.3: the raw_content of a recording goes to the fallback store as in a live search (old recordings have none)
            _raw.remember([{"url": r.get("href"), "raw_content": r["raw_content"]} for r in call["results"] if r.get("raw_content")])
            return [{k: v for k, v in r.items() if k != "raw_content"} for r in call["results"]]
        self.last_error = None
        results = orig(self, max_results)
        recorded = copy.deepcopy(results)
        for r in recorded:  # R-2.1.3: the raw_content the live search returned is kept in search.json, not in the answer
            text = _raw.raw_for(r.get("href", ""))
            if text:
                r["raw_content"] = text
        _record_call("search", key, {"query": self.query, "include_domains": self.query_domains},
                     {"results": recorded, "error": getattr(self, "last_error", None)})
        return results

    return search


# ---- which URLs a sub-query scraped -----------------------------------------------------------------------------------------
# Sub-queries run concurrently and the first one to see a URL scrapes it (visited_urls); the new URLs are shuffled. Both make the context
# of two identical searches differ, so the final list per sub-query is recorded and a replay hands the same list out again.


def search_recorded(retriever: Any, max_results: Any) -> bool:
    """MP-14: in replay, is this search in the recording (a gap query usually is not); outside replay always True."""
    if _STATE["mode"] != "replay":
        return True
    key = search_key(retriever.query, retriever.query_domains, "basic", max_results, getattr(retriever, "topic", None))
    with _lock:
        entry = _table("search").get(key)
        return bool(entry and entry["calls"])


def urls_record(query: str, urls: list) -> None:
    if _STATE["mode"] == "record":
        _record_call("urls", urls_key(query), {"query": query}, list(urls))


def urls_recorded(query: str) -> bool:
    """MP-14: in replay, is the URL list of this query in the recording (a gap query usually is not); True outside replay and for a recording
    that has no URL table (the search table decides then)."""
    if _STATE["mode"] != "replay":
        return True
    with _lock:
        table = _table("urls")
        entry = table.get(urls_key(query))
        return not table or bool(entry and entry["calls"])


def urls_replay(query: str) -> Optional[list]:
    """The recorded URL list of a sub-query in replay mode; None outside replay or for a recording made before this table existed."""
    if _STATE["mode"] != "replay":
        return None
    with _lock:
        if not _table("urls"):
            return None
    return _replay_call("urls", urls_key(query))


# ---- planner and subtopics (async functions) ---------------------------------------------------------------------------------


def wrap_subqueries(orig):
    async def plan(*args, **kwargs):
        m = _STATE["mode"]
        if m == "off":
            return await orig(*args, **kwargs)
        query = kwargs.get("query", args[0] if args else "")
        key = subqueries_key(query, kwargs.get("parent_query"), kwargs.get("report_type"))
        if m == "replay":
            return _replay_call("subqueries", key)
        out = await orig(*args, **kwargs)
        _record_call("subqueries", key, {"query": query, "parent_query": kwargs.get("parent_query"), "report_type": kwargs.get("report_type")},
                     list(out))
        return out

    return plan


def wrap_subtopics(orig, subtopics_class):
    async def construct(task, *args, **kwargs):
        m = _STATE["mode"]
        if m == "off":
            return await orig(task, *args, **kwargs)
        key = subtopics_key(task)
        if m == "replay":
            return subtopics_class(**_replay_call("subtopics", key))
        out = await orig(task, *args, **kwargs)
        data = out.dict() if hasattr(out, "dict") else {"subtopics": []}
        _record_call("subtopics", key, {"task": task}, data)
        return out

    return construct


# ---- downloaded pages ------------------------------------------------------------------------------------------------------


def _page_path(url: str) -> Path:
    return Path(_STATE["dir"]) / "pages" / f"{_url_name(url)}.json"


def wrap_session(session):
    """Return the session unchanged (off) or one whose `get` records / replays the raw answer of every URL."""
    if _STATE["mode"] == "off":
        return session
    import requests

    class CachingSession(requests.Session):
        def get(self, url, **kwargs):
            if _STATE["mode"] == "replay":
                rec = _read(_page_path(url))
                if rec is None:
                    with _lock:
                        _STATE["misses"].append(f"page:{url}")
                    raise CacheMiss(f"search cache miss: page {url} (recording {_STATE['dir']})")
                if "error" in rec:
                    exc = {"timeout": requests.exceptions.ReadTimeout, "connection": requests.exceptions.ConnectionError}.get(
                        rec["error"].get("kind"), requests.exceptions.RequestException)
                    raise exc(rec["error"].get("message", "recorded error"))
                resp = requests.Response()
                resp.status_code = rec["status"]
                resp.headers.update(rec.get("headers") or {})
                resp.encoding = rec.get("encoding")
                resp.url = url
                resp._content = base64.b64decode(rec["content_b64"])
                resp._content_consumed = True
                return resp
            _STATE["session_urls"].add(url)
            try:
                resp = super().get(url, **kwargs)
                content = resp.content
            except requests.exceptions.RequestException as e:
                kind = "timeout" if isinstance(e, requests.exceptions.Timeout) else "connection" if isinstance(e, requests.exceptions.ConnectionError) else "request"
                _write(_page_path(url), {"url": url, "error": {"kind": kind, "message": str(e)[:300]}})
                raise
            if len(content) > MAX_PAGE_BYTES:
                _write(_page_path(url), {"url": url, "error": {"kind": "request", "message": "page larger than the cache limit"}})
            else:
                _write(_page_path(url), {"url": url, "status": resp.status_code,
                                         "headers": {k: v for k, v in resp.headers.items() if k.lower() in ("content-type", "content-length")},
                                         "encoding": resp.encoding, "content_b64": base64.b64encode(content).decode()})
            return resp

    new = CachingSession()
    new.headers.update(session.headers)
    return new


def wrap_extract(orig):
    """Scraper.extract_data_from_url: scrapers that do not use the session (arxiv) are recorded / replayed by their result."""

    async def extract(self, link, session):
        m = _STATE["mode"]
        if m == "off":
            return await orig(self, link, session)
        rp = Path(_STATE["dir"]) / "results" / f"{_url_name(link)}.json"
        if m == "replay":
            rec = _read(rp)
            if rec is not None:
                return rec
            return await orig(self, link, session)
        res = await orig(self, link, session)
        if link not in _STATE["session_urls"] and isinstance(res, dict):
            _write(rp, res)
        return res

    return extract
