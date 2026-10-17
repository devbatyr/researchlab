"""§11: SEARCH_CACHE=off|record|replay - record a run's search and pages, replay them without the search API and the web."""

import ast
import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
for name in ("researchlab_cache", "researchlab_search"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
rc, rs = sys.modules["researchlab_cache"], sys.modules["researchlab_search"]

from app.domain.profiles import get_profile  # noqa: E402


@pytest.fixture(autouse=True)
def _off():
    rc.configure("off", None)
    yield
    rc.configure("off", None)


class Tavily:
    """Stands in for TavilySearch: counts the live calls."""

    live = 0

    def __init__(self, query, query_domains=None, topic="general"):
        self.query, self.query_domains, self.topic = query, query_domains or None, topic
        self.last_error = None

    def search(self, max_results=10):
        Tavily.live += 1
        if self.query == "limit":
            self.last_error = {"status": 432, "kind": "plan_limit"}
            return []
        return [{"href": f"https://example.org/{self.query}/{i}", "body": "b"} for i in range(max_results)]


WrappedTavily = type("WrappedTavily", (Tavily,), {})
WrappedTavily.search = rc.wrap_tavily_search(Tavily.search)


def test_off_changes_nothing(tmp_path):
    Tavily.live = 0
    assert len(WrappedTavily("q").search(3)) == 3 and Tavily.live == 1
    assert not list(tmp_path.iterdir())


def test_search_record_then_replay_gives_the_same_answers_without_a_live_call(tmp_path):
    rc.configure("record", str(tmp_path / "rec"))
    Tavily.live = 0
    live = [WrappedTavily("a").search(3), WrappedTavily("b", ["st.com"]).search(2), WrappedTavily("limit").search(3)]
    assert Tavily.live == 3
    rc.configure("replay", str(tmp_path / "rec"))
    t_limit = WrappedTavily("limit")
    again = [WrappedTavily("a").search(3), WrappedTavily("b", ["st.com"]).search(2), t_limit.search(3)]
    assert again == live and Tavily.live == 3  # no live call in the replay
    assert t_limit.last_error == {"status": 432, "kind": "plan_limit"}  # the recorded cause is replayed too


def test_replay_miss_is_an_error_with_the_key_and_never_a_live_call(tmp_path):
    rc.configure("record", str(tmp_path / "rec"))
    WrappedTavily("a").search(3)
    rc.configure("replay", str(tmp_path / "rec"))
    Tavily.live = 0
    for q, dom, n in (("other", None, 3), ("a", ["st.com"], 3), ("a", None, 4)):  # another query / include_domains / max_results
        with pytest.raises(rc.CacheMiss, match=r"search cache miss: search key [0-9a-f]{16}"):
            WrappedTavily(q, dom).search(n)
    assert Tavily.live == 0 and len(rc.misses()) == 3


def test_a_key_called_twice_keeps_both_answers_in_order(tmp_path):
    rc.configure("record", str(tmp_path / "rec"))
    calls = iter([[{"href": "https://one"}], [{"href": "https://two"}]])

    class Flaky(Tavily):
        def search(self, max_results=10):
            return next(calls)

    Flaky.search = rc.wrap_tavily_search(Flaky.search)
    assert [Flaky("q").search(5), Flaky("q").search(5)] == [[{"href": "https://one"}], [{"href": "https://two"}]]
    rc.configure("replay", str(tmp_path / "rec"))
    assert [Flaky("q").search(5), Flaky("q").search(5), Flaky("q").search(5)] == [[{"href": "https://one"}], [{"href": "https://two"}], [{"href": "https://two"}]]


def test_subqueries_and_subtopics_record_replay(tmp_path):
    class Subtopics:
        def __init__(self, subtopics):
            self.subtopics = subtopics

        def dict(self):
            return {"subtopics": self.subtopics}

    live = {"n": 0}

    async def plan(query, search_results=None, agent_role_prompt="", cfg=None, parent_query="", report_type="research_report", **kw):
        live["n"] += 1
        return ["aspect one", "model query", query]

    async def construct(task, data=None, config=None, subtopics=[]):
        live["n"] += 1
        return Subtopics([{"task": "a"}, {"task": "b"}])

    wplan, wcon = rc.wrap_subqueries(plan), rc.wrap_subtopics(construct, Subtopics)
    rc.configure("record", str(tmp_path / "rec"))
    r1 = asyncio.run(wplan(query="Q", search_results=[], parent_query="", report_type="research_report"))
    s1 = asyncio.run(wcon("Q", "ctx", None))
    assert live["n"] == 2 and s1.subtopics == [{"task": "a"}, {"task": "b"}]
    rc.configure("replay", str(tmp_path / "rec"))
    assert asyncio.run(wplan(query="Q", search_results=["different"], parent_query="", report_type="research_report")) == r1
    assert asyncio.run(wcon("Q", "other ctx", None)).subtopics == s1.subtopics and live["n"] == 2
    with pytest.raises(rc.CacheMiss):
        asyncio.run(wplan(query="Q2", search_results=[], parent_query="", report_type="research_report"))
    with pytest.raises(rc.CacheMiss):
        asyncio.run(wcon("Q2", "ctx", None))
    with pytest.raises(rc.CacheMiss):  # a subtopic researcher has another parent_query: another key
        asyncio.run(wplan(query="Q", search_results=[], parent_query="main", report_type="subtopic_report"))


class FakeResp:
    def __init__(self, content=b"<html>x</html>", status=200, ctype="text/html; charset=utf-8"):
        self.content, self.status_code, self.encoding = content, status, "utf-8"
        self.headers = {"Content-Type": ctype}


def _session_class(responses):
    import requests

    class Base(requests.Session):
        gets = 0

        def get(self, url, **kw):
            Base.gets += 1
            r = responses[url]
            if isinstance(r, Exception):
                raise r
            return r

    return Base


def test_pages_record_replay_including_failures_and_binary(tmp_path):
    import requests

    responses = {"https://a.example/p": FakeResp(), "https://a.example/doc.pdf": FakeResp(b"%PDF-1.4\x00\xff\xfe", ctype="application/pdf"),
                 "https://a.example/slow": requests.exceptions.ReadTimeout("read timeout=4"), "https://a.example/gone": FakeResp(b"nope", 404)}
    Base = _session_class(responses)
    rc.configure("record", str(tmp_path / "rec"))
    # wrap_session builds a CachingSession on requests.Session; patch its parent `get` through the fake
    sess = rc.wrap_session(Base())
    import requests as _r
    orig_get = _r.Session.get
    try:
        _r.Session.get = Base.get  # type: ignore[assignment]
        live_a = sess.get("https://a.example/p", timeout=4)
        live_pdf = sess.get("https://a.example/doc.pdf", stream=True)
        with pytest.raises(requests.exceptions.ReadTimeout):
            sess.get("https://a.example/slow", timeout=4)
        sess.get("https://a.example/gone")
        assert Base.gets == 4
        rc.configure("replay", str(tmp_path / "rec"))
        sess2 = rc.wrap_session(Base())
        Base.gets = 0
        a, pdf = sess2.get("https://a.example/p", timeout=4), sess2.get("https://a.example/doc.pdf", stream=True)
        assert (a.content, a.status_code, a.encoding) == (live_a.content, 200, "utf-8")
        assert pdf.content == live_pdf.content and b"".join(pdf.iter_content(chunk_size=4)) == live_pdf.content
        assert pdf.headers["content-type"] == "application/pdf"
        with pytest.raises(requests.exceptions.ReadTimeout):
            sess2.get("https://a.example/slow", timeout=4)
        assert sess2.get("https://a.example/gone").status_code == 404
        with pytest.raises(rc.CacheMiss, match="page https://a.example/never"):
            sess2.get("https://a.example/never")
        assert Base.gets == 0  # nothing went to the network in the replay
    finally:
        _r.Session.get = orig_get  # type: ignore[assignment]


def test_non_session_scrapers_are_recorded_by_their_result(tmp_path):
    result = {"url": "https://arxiv.org/abs/1", "raw_content": "x" * 200, "image_urls": [], "title": "T"}
    live = {"n": 0}

    class Scraper:
        async def extract_data_from_url(self, link, session):
            live["n"] += 1
            return result

    Scraper.extract_data_from_url = rc.wrap_extract(Scraper.extract_data_from_url)
    rc.configure("record", str(tmp_path / "rec"))
    assert asyncio.run(Scraper().extract_data_from_url("https://arxiv.org/abs/1", None)) == result
    rc.configure("replay", str(tmp_path / "rec"))
    assert asyncio.run(Scraper().extract_data_from_url("https://arxiv.org/abs/1", None)) == result and live["n"] == 1


def test_start_run_picks_the_recording_from_env_and_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("SEARCH_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("SEARCH_CACHE", "record")
    asyncio.run(rc.start_run({"run_id": "abc12345"}, "topic"))
    assert rc.mode() == "record" and (tmp_path / "abc12345" / "meta.json").exists()
    monkeypatch.setenv("SEARCH_CACHE", "replay")
    asyncio.run(rc.start_run({"search_replay": "abc12345"}, "topic"))
    assert rc.mode() == "replay"
    monkeypatch.setenv("SEARCH_CACHE", "off")
    asyncio.run(rc.start_run({}, "topic"))
    assert rc.mode() == "off"
    monkeypatch.setenv("SEARCH_CACHE", "bogus")
    asyncio.run(rc.start_run({}, "topic"))
    assert rc.mode() == "off"


def test_replay_without_a_recording_stops_with_an_error_message(tmp_path, monkeypatch):
    monkeypatch.setenv("SEARCH_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("SEARCH_CACHE", "replay")
    sent = []

    class WS:
        async def send_json(self, data):
            sent.append(data)

    for headers in ({}, {"search_replay": "missing"}):
        with pytest.raises(rc.CacheError):
            asyncio.run(rc.start_run(headers, "t", WS()))
    assert all(m["type"] == "error" and m["output"].startswith("search cache:") for m in sent) and len(sent) == 2


def test_no_sources_message_names_the_cache_misses(tmp_path):
    rc.configure("replay", str(tmp_path))
    try:
        WrappedTavily("x").search(3)
    except rc.CacheMiss:
        pass
    assert "search cache misses: search:" in rs.no_sources_message(None)


def test_end_to_end_search_method_record_then_replay_same_urls(tmp_path):
    """The patched `_search_relevant_source_urls` body (patch 18b) over the wrapped retriever: same URLs, zero live calls in a replay."""
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    new = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "apply" and len(node.args) >= 4 and ast.literal_eval(node.args[1]) == "patch_18b_two_pass_search":
            new = ast.literal_eval(node.args[3])
    assert new
    src = ("import asyncio\n\nclass R:\n    async def _get_new_urls(self, urls):\n        return list(urls)\n\n"
           "    async def _search_relevant_source_urls(self, query, query_domains=None):\n" + new + "        return sorted(new_search_urls)\n")
    ns: dict = {}
    exec(compile(src.replace("from ..researchlab_search import", "from researchlab_search import").replace("from ..researchlab_cache import", "from researchlab_cache import"), "p", "exec"), ns)
    prof = get_profile("hardware")
    headers = {"source_tiers": {k: prof[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}, "aspect_subqueries": ["STM32 SPI CR1"]}
    r = ns["R"]()
    r.researcher = type("X", (), {"headers": headers, "retrievers": [WrappedTavily], "websocket": None,
                                  "cfg": type("C", (), {"max_search_results_per_query": 3})()})()
    rc.configure("record", str(tmp_path / "rec"))
    Tavily.live = 0
    first = [asyncio.run(r._search_relevant_source_urls(q, [])) for q in ("STM32 SPI CR1", "plain model query")]
    live_calls = Tavily.live
    assert live_calls == 3  # two passes for the aspect, one for the model query
    rc.configure("replay", str(tmp_path / "rec"))
    second = [asyncio.run(r._search_relevant_source_urls(q, [])) for q in ("STM32 SPI CR1", "plain model query")]
    assert second == first and Tavily.live == live_calls


def test_the_urls_a_subquery_scraped_are_replayed_in_the_recorded_order_and_assignment(tmp_path):
    """Patched method + patch 21h tail: the shuffle and the visited filter are recorded, a replay does not search and does not shuffle."""
    import random

    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    bodies = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "apply" and len(node.args) >= 4:
            pid = ast.literal_eval(node.args[1])
            if pid in ("patch_18b_two_pass_search", "patch_21h_scrape_plan_record"):
                bodies[pid] = ast.literal_eval(node.args[3])
    head = bodies["patch_18b_two_pass_search"]
    tail = bodies["patch_21h_scrape_plan_record"]
    src = ("import asyncio, random\n\nclass R:\n    visited = set()\n    async def _get_new_urls(self, urls):\n        new = [u for u in urls if u not in self.visited]\n        self.visited.update(new)\n        return new\n\n"
           "    async def _search_relevant_source_urls(self, query, query_domains=None):\n" + head + tail)
    src = src.replace("from ..researchlab_search import", "from researchlab_search import").replace("from ..researchlab_cache import", "from researchlab_cache import")
    ns: dict = {}
    exec(compile(src, "patched", "exec"), ns)
    prof = get_profile("systems")
    headers = {"source_tiers": {k: prof[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}}

    def make():
        r = ns["R"]()
        r.visited = set()
        r.researcher = type("X", (), {"headers": headers, "retrievers": [WrappedTavily], "websocket": None,
                                      "cfg": type("C", (), {"max_search_results_per_query": 6})()})()
        return r

    rc.configure("record", str(tmp_path / "rec"))
    random.seed(1)
    r = make()
    first = [asyncio.run(r._search_relevant_source_urls(q, [])) for q in ("q one", "q two")]
    live = Tavily.live
    rc.configure("replay", str(tmp_path / "rec"))
    random.seed(99)  # another shuffle seed: the replay must not depend on it
    r = make()
    second = [asyncio.run(r._search_relevant_source_urls(q, [])) for q in ("q one", "q two")]
    assert second == first and Tavily.live == live
    # a recording made before the table existed falls back to the search answers
    (tmp_path / "rec" / "urls.json").unlink()
    rc.configure("replay", str(tmp_path / "rec"))
    r = make()
    assert sorted(asyncio.run(r._search_relevant_source_urls("q one", []))) == sorted(first[0]) and Tavily.live == live


@pytest.mark.parametrize("patch_id", ["patch_21b_tavily_cache", "patch_21h_scrape_plan_record", "patch_21c_subqueries_cache", "patch_21d_subtopics_cache", "patch_21e_scraper_session_cache",
                                      "patch_21f_scraper_extract_cache", "patch_21g_start_run"])
def test_patch_21_applies_once_and_is_idempotent(tmp_path, patch_id):
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "apply")
    ns: dict = {"os": __import__("os"), "sys": sys, "MARKER_PREFIX": "# researchlab-patch:"}
    exec(compile(ast.Module([fn], []), "apply", "exec"), ns)
    old = new = None
    markers = True
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "apply" and len(node.args) >= 4 and ast.literal_eval(node.args[1]) == patch_id:
            old, new = ast.literal_eval(node.args[2]), ast.literal_eval(node.args[3])
            markers = not any(k.arg == "add_marker" for k in node.keywords)
    f = tmp_path / "t.py"
    f.write_text("x = 1\n" + old + "\n", encoding="utf-8")
    ns["apply"](str(f), patch_id, old, new, add_marker=markers)
    once = f.read_text(encoding="utf-8")
    assert once != "x = 1\n" + old + "\n"
    ns["apply"](str(f), patch_id, old, new, add_marker=markers)
    assert f.read_text(encoding="utf-8") == once


# ---- R-2.1.3: raw_content in the recording --------------------------------------------------------------------------------------

raw = importlib.import_module("researchlab_raw")


class RawTavily(Tavily):
    """A live search that remembers raw_content for its results, as the patched TavilySearch.search does."""

    def search(self, max_results=10):
        Tavily.live += 1
        rows = [{"href": f"https://example.org/{self.query}/{i}", "body": "b"} for i in range(max_results)]
        raw.remember([{"url": rows[0]["href"], "raw_content": "page text " * 30}, {"url": rows[1]["href"], "raw_content": "tiny"}])
        return rows


RawTavily.search = rc.wrap_tavily_search(RawTavily.search)


def test_record_keeps_raw_content_in_search_json_and_replay_hands_it_to_the_fallback(tmp_path):
    import json

    raw._raw.clear()
    rc.configure("record", str(tmp_path / "rec"))
    live = RawTavily("q").search(3)
    assert all("raw_content" not in r for r in live)  # the answer of the search is unchanged
    saved = json.loads((tmp_path / "rec" / "search.json").read_text(encoding="utf-8"))
    rows = next(iter(saved.values()))["calls"][0]["results"]
    assert rows[0]["raw_content"].startswith("page text") and "raw_content" not in rows[1] and "raw_content" not in rows[2]  # too short: not kept
    raw._raw.clear()
    raw.take_fallbacks()
    rc.configure("replay", str(tmp_path / "rec"))
    again = RawTavily("q").search(3)
    assert again == live and raw.raw_for(live[0]["href"]).startswith("page text")
    out = asyncio.run(raw.wrap_raw_fallback(_empty_scrape)(None, live[0]["href"], None))
    assert out["raw_content"].startswith("page text") and raw.take_fallbacks()[0]["host"] == "example.org"


def test_an_old_recording_without_raw_content_replays_as_before(tmp_path):
    raw._raw.clear()
    rc.configure("record", str(tmp_path / "rec"))
    live = WrappedTavily("a").search(3)  # the stand-in never remembers raw text
    import json

    saved = json.loads((tmp_path / "rec" / "search.json").read_text(encoding="utf-8"))
    assert all("raw_content" not in r for e in saved.values() for c in e["calls"] for r in c["results"])
    rc.configure("replay", str(tmp_path / "rec"))
    assert WrappedTavily("a").search(3) == live and not raw._raw


async def _empty_scrape(self, link, session):
    return {"url": link, "raw_content": None, "image_urls": [], "title": ""}
