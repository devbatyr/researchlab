"""MP-14 (core 0.3.28): the second search pass on the gaps of the fact sheet - gaps, queries, the primary -> open order, replay without network,
record, run-wide numbers, the facts of the new chunks, errors, patch 27."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
for name in ("researchlab_source_meta", "researchlab_raw", "researchlab_chunking", "researchlab_context", "researchlab_facts", "researchlab_cache",
             "researchlab_search", "researchlab_gaps"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
g, cache, rc, rf = sys.modules["researchlab_gaps"], sys.modules["researchlab_cache"], sys.modules["researchlab_context"], sys.modules["researchlab_facts"]
_MINE = {n: sys.modules[n] for n in ("researchlab_cache", "researchlab_search", "researchlab_context", "researchlab_facts", "researchlab_source_meta")}

TOPIC = "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams"
ASPECTS = ["CR1/CR2 registers", "configuration bits", "timing diagrams", "DMA requests"]
PRIMARY = "st.com"
HEADERS = {"profile_id": "hardware", "source_tiers": {"primary_domains": [PRIMARY], "secondary_domains": [], "deny_domains": ["spam.example"]}}


def fact(aspect, n=1, quote="q"):
    return {"aspect": aspect, "claim": "c", "value": "", "unit": "", "source": n, "quote": quote}


def run(coro):
    return asyncio.run(coro)


def test_gaps_are_not_in_sources_first_then_partial_and_limited(monkeypatch):
    facts = [fact("CR1/CR2 registers", 1, "a"), fact("CR1/CR2 registers", 1, "b"), fact("configuration bits", 2, "c")]
    got = g.select_gaps(ASPECTS, facts, 3)
    assert [(x["aspect"], x["reason"]) for x in got] == [("timing diagrams", "no_facts"), ("DMA requests", "no_facts"), ("configuration bits", "one_fact")]
    assert [x["aspect"] for x in g.select_gaps(ASPECTS, facts, 1)] == ["timing diagrams"]
    monkeypatch.delenv("GAP_SEARCH_MAX_QUERIES", raising=False)
    assert len(g.select_gaps(ASPECTS, [])) == 3 and g.select_gaps(ASPECTS, [fact(a, 1, a) for a in ASPECTS for _ in (1, 2)]) == []
    monkeypatch.setenv("GAP_SEARCH_MAX_QUERIES", "bogus")
    assert g.max_queries() == 3


NUMBERED = ("[1] Source: https://www.st.com/rm | Tier: primary | Type: docs\nTitle: T\nContent: x\n\n"
            "[2] Source: https://blog.example/b | Tier: community | Type: article\nTitle: T\nContent: y\n\n"
            "[3] Source: https://forum.example/c | Tier: community | Type: other\nTitle: T\nContent: z\n")


def test_tiers_are_read_from_the_headers_of_the_numbered_context():
    assert g.tiers_of_numbered(NUMBERED) == {1: "primary", 2: "community", 3: "community"} and g.tiers_of_numbered("") == {}


def test_an_aspect_with_enough_facts_but_none_from_a_primary_source_is_a_gap_last():
    tiers = g.tiers_of_numbered(NUMBERED)
    facts = [fact("CR1/CR2 registers", 2, "a"), fact("CR1/CR2 registers", 3, "b"),  # two facts, no primary source
             fact("configuration bits", 1, "c"), fact("configuration bits", 2, "d"),  # two facts, one primary: not a gap
             fact("timing diagrams", 3, "e")]  # one fact (and not primary): one_fact, not no_primary
    got = g.select_gaps(ASPECTS, facts, 5, tiers, True)
    assert [(x["aspect"], x["reason"]) for x in got] == [("DMA requests", "no_facts"), ("timing diagrams", "one_fact"), ("CR1/CR2 registers", "no_primary")]
    assert [x["aspect"] for x in g.select_gaps(ASPECTS, facts, 2, tiers, True)] == ["DMA requests", "timing diagrams"]  # the limit cuts from the end
    # the rule needs primary domains in the profile and known tiers; without them two facts are enough
    assert [x["reason"] for x in g.select_gaps(ASPECTS, facts, 5, tiers, False)] == ["no_facts", "one_fact"]
    assert [x["reason"] for x in g.select_gaps(ASPECTS, facts, 5, {}, True)] == ["no_facts", "one_fact"]
    assert g.aspect_stats(ASPECTS, facts, tiers)[1] == ("configuration bits", 2, 1)


def test_the_gap_pass_gets_the_tiers_from_the_numbered_context_and_names_the_reason():
    facts = [fact(a, 2, a + str(i)) for a in ASPECTS[:3] for i in (1, 2)] + [fact("DMA requests", 1, "d1"), fact("DMA requests", 1, "d2")]
    res = run(g.gap_pass(Conductor(), TOPIC, HEADERS, ASPECTS, facts, Ws(), NUMBERED))
    assert [x["reason"] for x in res["gaps"]] == ["no_primary"] * 3 and res["stats"]["queries"] == 3
    assert [x["reason"] for x in res["stats"]["gaps"]] == ["no_primary"] * 3
    no_primary_domains = {"profile_id": "systems", "source_tiers": {"primary_domains": [], "secondary_domains": [], "deny_domains": []}}
    assert run(g.gap_pass(Conductor(), TOPIC, no_primary_domains, ASPECTS, facts, Ws(), NUMBERED))["stats"]["queries"] == 0


def test_queries_use_the_subject_before_the_colon_and_the_profile_suffix():
    gaps = [{"aspect": "timing diagrams", "status": "not in sources"}]
    assert g.build_queries(TOPIC, gaps, "hardware") == ["STM32 hardware SPI controller specification timing diagrams register map"]
    assert g.build_queries("Raft: leader election", [{"aspect": "leader election", "status": "partial"}], "systems") == ["Raft leader election documentation"]
    assert g.build_queries("Raft", [{"aspect": "log", "status": "partial"}]) == ["Raft log specification"]


def test_flag_default_true(monkeypatch):
    monkeypatch.delenv("GAP_SEARCH_ENABLED", raising=False)
    assert g.enabled() is True
    monkeypatch.setenv("GAP_SEARCH_ENABLED", "false")
    assert g.enabled() is False


def chunk(url, text="x"):
    return f"Source: {url}\nTitle: T\nContent: {text}\n"


def test_new_primary_chunks_go_before_the_old_text_and_the_others_after_it():
    old = chunk("https://old.example/a", "old")
    new = chunk("https://blog.example/b", "blog") + "\n" + chunk(f"https://www.{PRIMARY}/doc", "primary")
    m = g.merge_context(old, new, HEADERS["source_tiers"])
    assert m["new_chunks"] == 2 and m["new_primary"] == 1
    assert m["text"].index("primary") < m["text"].index("old") < m["text"].index("blog")


def test_numbers_of_sources_are_run_wide_across_the_second_build():
    registry: dict = {}
    first = rc.build_context(chunk("https://old.example/a", "old " * 30), HEADERS["source_tiers"], registry, 100000, 4, "q", "research_report")
    assert registry == {"https://old.example/a": 1}
    merged = g.merge_context("https://old.example/a" and chunk("https://old.example/a", "old " * 30), chunk(f"https://www.{PRIMARY}/doc", "new " * 30), HEADERS["source_tiers"])
    second = rc.build_context(merged["text"], HEADERS["source_tiers"], registry, 100000, 4, "q", "research_report")
    assert first["built"] and second["built"] and registry == {"https://old.example/a": 1, f"https://www.{PRIMARY}/doc": 2}
    assert "[1] Source: https://old.example/a" in second["text"] and f"[2] Source: https://www.{PRIMARY}/doc" in second["text"]
    assert f"[2] Source: https://www.{PRIMARY}/doc" in g.blocks_for(second["text"], [2]) and "[1] Source" not in g.blocks_for(second["text"], [2])


def test_facts_merge_without_repeats_in_the_order_of_the_aspects():
    old = [fact("timing diagrams", 1, "t1"), fact("CR1/CR2 registers", 1, "r1")]
    new = [fact("DMA requests", 3, "d1"), fact("timing diagrams", 1, "t1"), fact("configuration bits", 3, "c1")]
    out = g.merge_facts(old, new, ASPECTS, 10)
    assert [f["quote"] for f in out] == ["r1", "c1", "t1", "d1"]
    assert len(g.merge_facts(old, new, ASPECTS, 2)) == 2


def test_stats_of_two_builds_add_the_counters_the_first_build_consumed():
    out = g.merge_stats({"chunk_cuts": 5, "raw_fallback": 1, "subtopics_context_chars": None}, {"chunk_cuts": 0, "raw_fallback": 0, "kind": "x"})
    assert out["chunk_cuts"] == 5 and out["raw_fallback"] == 1 and out["kind"] == "x"
    assert g.merge_stats(None, {"a": 1}) == {"a": 1}


# ---- the search side ----------------------------------------------------------------------------------------------------------------------------------


class FakeRetriever:
    answers: dict = {}
    calls: list = []
    fail = False

    def __init__(self, query, query_domains=None):
        self.query, self.query_domains, self.topic, self.last_error = query, list(query_domains or []), "general", None

    def search(self, max_results=10):
        FakeRetriever.calls.append((self.query, tuple(self.query_domains)))
        if FakeRetriever.fail:
            raise RuntimeError("tavily is down")
        return [{"href": u, "body": "b"} for u in FakeRetriever.answers.get((self.query, tuple(self.query_domains)), [])]


class Conductor:
    def __init__(self):
        self.visited = set()
        outer = self

        class Cfg:
            max_search_results_per_query = 5

        class Scraper:
            async def browse_urls(self, urls):
                return [{"url": u, "raw_content": "page " * 20} for u in urls]

        class Ctx:
            async def get_similar_content_by_query(self, q, data):
                return "\n".join(chunk(d["url"], f"about {q}") for d in data) if data else ""

        class R:
            retrievers = [FakeRetriever]
            cfg = Cfg()
            scraper_manager = Scraper()
            context_manager = Ctx()

        self.researcher = R()
        self.outer = outer

    async def _get_new_urls(self, urls):
        new = [u for u in urls if u not in self.visited]
        self.visited.update(new)
        return new


class Ws:
    def __init__(self):
        self.sent = []

    async def send_json(self, data):
        self.sent.append(data)


@pytest.fixture(autouse=True)
def _reset():
    saved = {n: sys.modules.get(n) for n in _MINE}
    sys.modules.update(_MINE)  # other test files load their own copies under the same names; the gaps module imports by name at call time
    FakeRetriever.answers, FakeRetriever.calls, FakeRetriever.fail = {}, [], False
    cache.configure("off", None)
    yield
    cache.configure("off", None)
    for n, m in saved.items():
        if m is not None:
            sys.modules[n] = m


def test_primary_pass_first_and_the_open_pass_only_when_primary_gave_nothing():
    q1, q2 = "q one", "q two"
    FakeRetriever.answers = {(q1, (PRIMARY,)): [f"https://www.{PRIMARY}/a"], (q2, ()): ["https://other.example/b", "https://spam.example/c"]}
    ws = Ws()
    res = run(g.run_gap_search(Conductor(), [q1, q2], HEADERS, ws))
    assert FakeRetriever.calls == [(q1, (PRIMARY,)), (q2, (PRIMARY,)), (q2, ())]  # q1 has no open pass
    st = res["stats"]
    assert st["queries"] == 2 and st["tavily_requests"] == 3 and st["urls"] == 2 and st["skipped_replay"] == 0 and st["error"] is None
    assert "https://www.st.com/a" in res["text"] and "https://other.example/b" in res["text"] and "spam.example" not in res["text"]
    searches = [d["search_stats"] for d in ws.sent]
    assert [s["kind"] for s in searches] == ["gap", "gap"] and sum(p["tavily_requests"] for s in searches for p in s["passes"]) == 3


def test_a_url_the_main_search_visited_is_not_scraped_again():
    FakeRetriever.answers = {("q", (PRIMARY,)): [f"https://www.{PRIMARY}/a"]}
    c = Conductor()
    c.visited.add(f"https://www.{PRIMARY}/a")
    res = run(g.run_gap_search(c, ["q"], HEADERS, Ws()))
    assert res["text"] == "" and res["stats"]["urls"] == 0


def test_replay_never_calls_the_network_and_counts_a_query_once(tmp_path):
    cache.configure("replay", str(tmp_path))
    res = run(g.run_gap_search(Conductor(), ["a", "b", "c"], HEADERS, Ws()))
    assert FakeRetriever.calls == []
    assert res["stats"] == {**res["stats"], "queries": 3, "skipped_replay": 3, "tavily_requests": 0, "urls": 0, "error": None} and res["text"] == ""


def test_replay_with_a_recording_that_has_the_url_table_still_skips_an_unrecorded_gap_query(tmp_path):
    (tmp_path / "urls.json").write_text(json.dumps({cache.urls_key("main query"): {"query": "main query", "calls": [["https://x.example/p"]]}}))
    cache.configure("replay", str(tmp_path))
    assert cache.urls_recorded("main query") is True and cache.urls_recorded("gap query") is False
    res = run(g.run_gap_search(Conductor(), ["gap query", "other gap"], HEADERS, Ws()))
    assert FakeRetriever.calls == [] and res["stats"]["skipped_replay"] == 2 and res["stats"]["error"] is None and cache.misses() == []


def test_replay_gives_a_recorded_search_back(tmp_path):
    rec = FakeRetriever("q", query_domains=[PRIMARY])
    key = cache.search_key(rec.query, rec.query_domains, "basic", 5, rec.topic)
    (tmp_path / "search.json").write_text(json.dumps({key: {"query": "q", "include_domains": [PRIMARY], "calls": [{"results": [{"href": f"https://www.{PRIMARY}/a"}], "error": None}]}}))
    cache.configure("replay", str(tmp_path))
    assert cache.search_recorded(rec, 5) is True and cache.search_recorded(FakeRetriever("other", [PRIMARY]), 5) is False
    FakeRetriever.answers = {("q", (PRIMARY,)): [f"https://www.{PRIMARY}/a"]}
    res = run(g.run_gap_search(Conductor(), ["q"], HEADERS, Ws()))
    assert res["stats"]["skipped_replay"] == 0 and res["stats"]["tavily_requests"] == 0 and res["stats"]["urls"] == 1


def test_record_writes_the_gap_queries_into_the_recording(tmp_path):
    cache.configure("record", str(tmp_path))

    class Recorded(FakeRetriever):
        search = cache.wrap_tavily_search(FakeRetriever.search)

    c = Conductor()
    c.researcher.retrievers = [Recorded]
    FakeRetriever.answers = {("q", (PRIMARY,)): [f"https://www.{PRIMARY}/a"]}
    res = run(g.run_gap_search(c, ["q"], HEADERS, Ws()))
    assert res["stats"]["tavily_requests"] == 1
    data = json.loads((tmp_path / "search.json").read_text())
    assert [v["query"] for v in data.values()] == ["q"] and json.loads((tmp_path / "urls.json").read_text())


def test_a_failing_search_is_recorded_as_the_error_and_does_not_raise():
    FakeRetriever.fail = True
    res = run(g.run_gap_search(Conductor(), ["a", "b"], HEADERS, Ws()))
    assert res["text"] == "" and "tavily is down" in res["stats"]["error"] and res["stats"]["queries"] == 2


def test_gap_pass_is_off_without_a_conductor_or_by_the_flag(monkeypatch):
    facts = [fact("CR1/CR2 registers", 1, "a")] * 2
    assert run(g.gap_pass(None, TOPIC, HEADERS, ASPECTS, facts)) is None
    res = run(g.gap_pass(Conductor(), TOPIC, HEADERS, ASPECTS, facts, Ws()))
    assert res["stats"]["query_texts"] == [f"STM32 hardware SPI controller specification {a} register map" for a in ("configuration bits", "timing diagrams", "DMA requests")]
    assert [x["reason"] for x in res["gaps"]] == ["no_facts"] * 3 and "status" not in res["gaps"][0]
    monkeypatch.setenv("GAP_SEARCH_ENABLED", "false")
    assert run(g.gap_pass(Conductor(), TOPIC, HEADERS, ASPECTS, facts)) is None
    monkeypatch.setenv("GAP_SEARCH_ENABLED", "true")
    full = [fact(a, 1, a + str(i)) for a in ASPECTS for i in (1, 2)]
    assert run(g.gap_pass(Conductor(), TOPIC, HEADERS, ASPECTS, full))["stats"]["queries"] == 0


def test_the_facts_of_the_new_chunks_are_checked_against_the_context_the_writer_gets():
    numbered = "[2] Source: https://www.st.com/a | Tier: primary | Type: docs\nTitle: T\nContent: SPI_CR1 bit BIDIMODE selects the data mode.\n"
    answer = json.dumps({"facts": [fact("timing diagrams", 2, "BIDIMODE selects the data mode"), fact("timing diagrams", 9, "BIDIMODE selects the data mode"),
                                    fact("DMA requests", 2, "not in the text")]})

    async def chat(messages, model, provider):
        return answer

    old = [fact("CR1/CR2 registers", 1, "r1")]
    gaps = [{"aspect": "timing diagrams", "status": "not in sources"}, {"aspect": "DMA requests", "status": "not in sources"}]
    merged, res = run(g.add_facts(old, numbered, gaps, ASPECTS, model="m", provider="p", query="q", verify_context=numbered, chat=chat))
    assert [f["source"] for f in merged] == [1, 2] and res["dropped"] == {"no_source": 1, "no_quote_match": 1} and res["kind"] == "gap"


def test_gap_chunks_reach_a_subtopic_only_through_its_own_sources():
    sub = chunk("https://www.st.com/a", "mine") + chunk("https://x.example/b", "other")
    gap = chunk("https://www.st.com/a", "gap text") + chunk("https://elsewhere.example/c", "not mine")
    out = g.add_chunks_for_sources(sub, gap)
    assert "gap text" in out and "not mine" not in out and g.add_chunks_for_sources(sub, None) == sub


# ---- patch 27 ------------------------------------------------------------------------------------------------------------------------------------


def _patches():
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "apply":
            a = node.value.args
            if len(a) >= 4 and all(isinstance(x, ast.Constant) for x in a[1:4]):
                out[a[1].value] = (a[2].value, a[3].value)
    return out


def test_patch_27_runs_after_the_sheet_and_rebuilds_the_context_once_with_the_full_sheet():
    p = _patches()
    old, new = p["patch_27d_gap_pass"]
    assert old in new and "_gap_pass(getattr(websocket, \"_researchlab_conductor\", None)" in new
    assert new.index("_gap_merge(_raw_context") < new.index("_researchlab_build(_merged") < new.index("_gap_add_facts(") and "_weak0" in new
    assert "verify_context=_numbered_ctx" in new and '"kind": "gap_search"' in new
    _, raw = p["patch_27c_raw_context"]
    assert raw.index("_raw_context = context") < raw.index("_researchlab_build(context")
    assert "_researchlab_conductor" in p["patch_27b_keep_conductor"][1]
    _, e = p["patch_26e_main_fact_sheet"]
    assert "number=_researchlab_number_sources" in e


def test_the_numbered_context_reaches_the_gap_pass_in_both_places():
    assert '_gap_pass(getattr(websocket, "_researchlab_conductor", None), query, headers, _asp, _fs["facts"], websocket, _numbered_ctx)' in _patches()["patch_27d_gap_pass"][1]
    assert "res[\"facts\"], websocket, numbered_context)" in (EXT / "researchlab_facts.py").read_text(encoding="utf-8")


def test_dry_run_script_prints_aspects_gaps_queries_domains_and_the_credit_bound():
    src = (ROOT / "scripts" / "gap_dry_run.py").read_text(encoding="utf-8")
    assert "include_domains of the primary pass" in src and "credits upper bound" in src and "g.select_gaps(aspects, facts, 3, tiers" in src
