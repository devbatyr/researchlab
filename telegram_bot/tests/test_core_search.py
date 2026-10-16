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
    exec(compile(src.replace("from ..researchlab_search import", "from researchlab_search import"), "patched", "exec"), ns)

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
