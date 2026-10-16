"""Wave 2, MP-12 / MP-13 in the core: the two-pass search plan, the deny filter before scraping, patches 18a-18e."""

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
_spec = importlib.util.spec_from_file_location("researchlab_search", EXT / "researchlab_search.py")
assert _spec and _spec.loader
rs = importlib.util.module_from_spec(_spec)
sys.modules["researchlab_search"] = rs
_spec.loader.exec_module(rs)

from app.domain.profiles import get_profile  # noqa: E402

HW, SYS, DD = get_profile("hardware"), get_profile("systems"), get_profile("due_diligence")


def headers(profile, pinned=(), aspects=()):
    return {"source_tiers": {k: profile[k] for k in ("primary_domains", "secondary_domains", "deny_domains")},
            "pinned_subqueries": list(pinned), "aspect_subqueries": list(aspects)}


def test_pinned_and_aspect_queries_run_twice_primary_first_other_queries_once():
    h = headers(HW, pinned=["STM32 SPI reference manual"], aspects=["STM32 SPI CR1/CR2 registers"])
    for q in ("STM32 SPI reference manual", "STM32 SPI CR1/CR2 registers"):
        plan = rs.passes_for(q, h, [])
        assert [p["name"] for p in plan] == ["primary", "open"]
        assert plan[0]["include"] == HW["primary_domains"] and plan[1]["include"] == []
    model_query = rs.passes_for("stm32 spi clock polarity", h, [])
    assert [(p["name"], p["include"]) for p in model_query] == [("single", [])]


def test_a_profile_without_primary_domains_and_a_caller_given_domain_list_use_one_pass():
    assert [p["name"] for p in rs.passes_for("Q", headers(DD, aspects=["Q"]), [])] == ["single"]
    assert [p["name"] for p in rs.passes_for("Q", {}, [])] == ["single"]
    given = rs.passes_for("Q", headers(HW, aspects=["Q"]), ["example.org"])
    assert given == [{"name": "single", "include": ["example.org"]}]


def test_results_are_merged_primary_first_without_duplicates_and_deny_is_dropped_before_scraping():
    h = headers(SYS, aspects=["Linux io_uring zero-copy mechanisms"])
    results = [
        {"name": "primary", "include_domains": 6, "tavily_requests": 1, "urls": ["https://man7.org/a", "https://docs.kernel.org/b"]},
        {"name": "open", "include_domains": 0, "tavily_requests": 1,
         "urls": ["https://man7.org/a", "https://www.youtube.com/watch?v=1", "https://blog.example.com/c", "https://www.amazon.de/dp/1",
                  "https://docs.aws.amazon.com/x"]},
    ]
    done = rs.finish_search("Linux io_uring zero-copy mechanisms", results, h)
    assert done["urls"] == ["https://man7.org/a", "https://docs.kernel.org/b", "https://blog.example.com/c", "https://docs.aws.amazon.com/x"]
    st = done["stats"]
    assert (st["urls_before_deny"], st["urls_after_deny"]) == (6, 4)
    assert st["denied"] == ["amazon.de", "youtube.com"]
    assert [(p["name"], p["tavily_requests"], p["urls"]) for p in st["passes"]] == [("primary", 1, 2), ("open", 1, 5)]


def test_without_tiers_nothing_is_dropped():
    done = rs.finish_search("Q", [{"name": "single", "include_domains": 0, "tavily_requests": 1, "urls": ["https://youtube.com/x", None, ""]}], {})
    assert done["urls"] == ["https://youtube.com/x"] and done["stats"]["urls_after_deny"] == 1


# ---- patches 18a-18e ---------------------------------------------------------------------------------------------------------

_TREE = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))


def _apply_fn():
    fn = next(n for n in _TREE.body if isinstance(n, ast.FunctionDef) and n.name == "apply")
    ns: dict = {"os": __import__("os"), "sys": sys, "MARKER_PREFIX": "# researchlab-patch:"}
    exec(compile(ast.Module([fn], []), "apply", "exec"), ns)
    return ns["apply"]


def _args(patch_id):
    for node in ast.walk(_TREE):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "apply" and len(node.args) >= 4:
            if ast.literal_eval(node.args[1]) == patch_id:
                return ast.literal_eval(node.args[2]), ast.literal_eval(node.args[3])
    raise AssertionError(patch_id)


@pytest.mark.parametrize("patch_id", ["patch_18b_two_pass_search", "patch_18c_plan_search_stats", "patch_18d_search_stats_branch", "patch_18e_aspect_subqueries"])
def test_patch_18_applies_once_and_is_idempotent(tmp_path, patch_id):
    old, new = _args(patch_id)
    f = tmp_path / "target.py"
    f.write_text("x = 1\n" + old + "y = 2\n", encoding="utf-8")
    apply = _apply_fn()
    apply(str(f), patch_id, old, new)
    once = f.read_text(encoding="utf-8")
    assert once != "x = 1\n" + old + "y = 2\n" and f"# researchlab-patch:{patch_id}" in once
    apply(str(f), patch_id, old, new)
    assert f.read_text(encoding="utf-8") == once


def test_patched_search_method_is_valid_python_and_filters_deny_before_get_new_urls():
    """Run the replacement body with fakes: two passes for an aspect query, one for a model query, deny never reaches _get_new_urls."""
    import asyncio

    old, new = _args("patch_18b_two_pass_search")
    src = ("import asyncio, random\n\nclass R:\n    async def _get_new_urls(self, urls):\n        self.scraped = list(urls)\n        return list(urls)\n\n"
           "    async def _search_relevant_source_urls(self, query, query_domains=None):\n" + new + "        random.shuffle(new_search_urls)\n        return new_search_urls\n")
    ns: dict = {}
    sys.modules["fake_pkg"] = type(sys)("fake_pkg")
    exec(compile(src.replace("from ..researchlab_search import", "from researchlab_search import").replace("from ..researchlab_cache import", "from researchlab_cache import"), "patched", "exec"), ns)

    calls = []

    class Retriever:
        def __init__(self, query, query_domains=None):
            self.q, self.d = query, query_domains

        def search(self, max_results=5):
            calls.append((self.q, tuple(self.d or ())))
            if self.d:
                return [{"href": "https://docs.kernel.org/primary"}]
            return [{"href": "https://docs.kernel.org/primary"}, {"href": "https://www.youtube.com/watch?v=1"}, {"href": "https://blog.example.com/x"}]

    sent = []

    class WS:
        async def send_json(self, data):
            sent.append(data)

    r = ns["R"]()
    r.researcher = type("X", (), {"headers": headers(SYS, aspects=["Linux io_uring zero-copy mechanisms"]), "retrievers": [Retriever], "websocket": WS(),
                                  "cfg": type("C", (), {"max_search_results_per_query": 5})()})()
    urls = asyncio.run(r._search_relevant_source_urls("Linux io_uring zero-copy mechanisms", []))
    assert sorted(urls) == ["https://blog.example.com/x", "https://docs.kernel.org/primary"] and not any("youtube" in u for u in r.scraped)
    assert [c[1] != () for c in calls] == [True, False]  # primary pass (include_domains given) then the open one
    st = sent[0]["search_stats"]
    assert [p["name"] for p in st["passes"]] == ["primary", "open"] and (st["urls_before_deny"], st["urls_after_deny"]) == (3, 2)
    calls.clear()
    asyncio.run(r._search_relevant_source_urls("a model query", []))
    assert len(calls) == 1 and calls[0][1] == ()


# ---- R-2.1 / R-2.2 ---------------------------------------------------------------------------------------------------------


def test_primary_pass_keeps_only_primary_tier_urls_and_counts_the_rest():
    h = headers(HW, aspects=["STM32 SPI reference manual"])
    results = [
        {"name": "primary", "include_domains": 7, "tavily_requests": 1, "urls": [
            "https://www.st.com/resource/en/reference_manual/rm0090.pdf", "https://community.st.com/stm32-mcus-products-25/spi-timing-117617",
            "https://www.st.com/resource/en/application_note/an5543.pdf"]},
        {"name": "open", "include_domains": 0, "tavily_requests": 1, "urls": ["https://community.st.com/stm32-mcus-products-25/spi-timing-117617", "https://example.com/x"]},
    ]
    done = rs.finish_search("STM32 SPI reference manual", results, h)
    assert done["urls"] == ["https://www.st.com/resource/en/reference_manual/rm0090.pdf", "https://www.st.com/resource/en/application_note/an5543.pdf",
                            "https://community.st.com/stm32-mcus-products-25/spi-timing-117617", "https://example.com/x"]  # the forum only via the open pass
    primary, opened = done["stats"]["passes"]
    assert (primary["urls"], primary["not_primary"], opened["not_primary"]) == (3, 1, 0)


def test_search_errors_are_classified_and_an_empty_answer_is_not_an_error():
    class Resp:
        def __init__(self, code):
            self.status_code = code

    class HTTPError(Exception):
        def __init__(self, code):
            super().__init__(f"{code} Client Error")
            self.response = Resp(code)

    kinds = {432: "plan_limit", 433: "plan_limit", 429: "rate_limit", 401: "auth", 403: "auth", 500: "server", 503: "server", 404: "http"}
    for code, kind in kinds.items():
        assert rs.classify_search_error(HTTPError(code)) == {"status": code, "kind": kind}
    assert rs.classify_search_error(Exception("No results found with Tavily API search.")) is None

    class ReadTimeout(Exception):
        pass

    class ConnectionError_(Exception):
        pass

    assert rs.classify_search_error(ReadTimeout("x")) == {"status": None, "kind": "timeout"}
    assert rs.classify_search_error(ConnectionError_("x"))["kind"] == "network"


def test_errors_of_the_passes_go_to_the_search_stats():
    done = rs.finish_search("Q", [{"name": "single", "include_domains": 0, "tavily_requests": 1, "urls": [], "errors": [{"status": 432, "kind": "plan_limit"}]}], {})
    assert done["stats"]["errors"] == [{"pass": "single", "status": 432, "kind": "plan_limit"}]


def test_has_sources_and_the_no_sources_stop():
    import asyncio

    assert not rs.has_sources([]) and not rs.has_sources("") and not rs.has_sources(["  ", ""]) and not rs.has_sources(None)
    assert rs.has_sources("Source: x") and rs.has_sources(["", "Source: x"])

    sent = []

    class WS:
        _researchlab_search_errors = {"432": 12}

        async def send_json(self, data):
            sent.append(data)

    with pytest.raises(RuntimeError, match=r"^no_sources: .*432x12"):
        asyncio.run(rs.stop_no_sources(WS()))
    assert sent == [{"type": "error", "output": "no_sources: the research found no sources (432x12)"}]
    with pytest.raises(RuntimeError, match="^no_sources"):
        asyncio.run(rs.stop_no_sources(None))


@pytest.mark.parametrize("patch_id", ["patch_19a_tavily_last_error", "patch_19b_basic_no_sources", "patch_19c_detailed_initial_no_sources",
                                      "patch_19d_subtopic_without_sources_is_skipped", "patch_19e_all_subtopics_skipped", "patch_19f_subtopics_skipped_branch"])
def test_patch_19_applies_once_and_is_idempotent(tmp_path, patch_id):
    old, new = _args(patch_id)
    f = tmp_path / "target.py"
    f.write_text("x = 1\n" + old + "y = 2\n", encoding="utf-8")
    apply = _apply_fn()
    apply(str(f), patch_id, old, new)
    once = f.read_text(encoding="utf-8")
    assert once != "x = 1\n" + old + "y = 2\n"
    apply(str(f), patch_id, old, new)
    assert f.read_text(encoding="utf-8") == once


def test_detailed_flow_skips_a_subtopic_without_sources_and_stops_when_all_are_skipped():
    """Run the patched bodies of DetailedReport with fakes: skip -> trace entry, the other subtopics are written, none left -> no_sources."""
    import asyncio

    old_c, new_c = _args("patch_19d_subtopic_without_sources_is_skipped")
    old_e, new_e = _args("patch_19e_all_subtopics_skipped")
    sent = []

    class WS:
        _researchlab_search_errors = {"432": 3}

        async def send_json(self, data):
            sent.append(data)

    src = (
        "class D:\n"
        "    def __init__(self, ws, sub_contexts):\n"
        "        self.websocket, self.sub_contexts = ws, sub_contexts\n"
        "    async def _one(self, subtopic):\n"
        "        current_subtopic_task = subtopic['task']\n"
        "        subtopic_assistant = type('A', (), {'context': self.sub_contexts[current_subtopic_task]})()\n"
        + new_c
        + "        return {'topic': subtopic, 'report': 'REPORT ' + current_subtopic_task}\n"
        "    async def _generate_subtopic_reports(self, subtopics):\n"
        "        subtopic_reports = []\n"
        "        subtopics_report_body = ''\n"
        "        for subtopic in subtopics:\n"
        "            result = await self._one(subtopic)\n"
        "            if result['report']:\n"
        "                subtopic_reports.append(result)\n"
        "                subtopics_report_body += result['report']\n"
        + new_e.replace("        return", "        return", 1)
    )
    src = src.replace("        await subtopic_assistant.conduct_research()\n", "")
    ns: dict = {}
    sys.modules["gpt_researcher"] = type(sys)("gpt_researcher")
    sys.modules["gpt_researcher.researchlab_search"] = rs
    exec(compile(src, "detailed", "exec"), ns)
    subtopics = [{"task": "a"}, {"task": "b"}, {"task": "c"}]
    d = ns["D"](WS(), {"a": "Source: x\nTitle: t\nContent: c", "b": [], "c": ""})
    reports, body = asyncio.run(d._generate_subtopic_reports(subtopics))
    assert [r["topic"]["task"] for r in reports] == ["a"] and body == "REPORT a"
    assert [m["subtopics_skipped"] for m in sent] == [{"subtopic": "b", "reason": "no_sources"}, {"subtopic": "c", "reason": "no_sources"}]
    sent.clear()
    d2 = ns["D"](WS(), {"a": [], "b": ""})
    with pytest.raises(RuntimeError, match="^no_sources"):
        asyncio.run(d2._generate_subtopic_reports([{"task": "a"}, {"task": "b"}]))
    assert sent[-1]["type"] == "error" and sent[-1]["output"].startswith("no_sources")
