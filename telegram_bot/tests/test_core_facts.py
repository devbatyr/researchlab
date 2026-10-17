"""MP-30 (core 0.3.27): the fact sheet - verification of quotes, the writer block and its fitting, the call, patch 26."""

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
for name in ("researchlab_context", "researchlab_facts"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
rf = sys.modules["researchlab_facts"]

CTX = ("[1] Source: https://man7.org/a | Tier: primary | Type: docs\nTitle: A\nContent: The “SPE” bit —  enables the  peripheral.\nSecond line: BR[2:0] = 011 gives fPCLK/16.\n\n"
       "[2] Source: https://example.org/b | Tier: community | Type: other\nTitle: B\nContent: Mode 3 means CPOL=1, CPHA=1.\n")


def fact(n=1, quote="The \"SPE\" bit - enables the peripheral.", **kw):
    return {"aspect": "registers", "claim": "SPE enables the peripheral", "value": "", "unit": "", "source": n, "quote": quote, **kw}


def test_normalisation_makes_quotes_dashes_ligatures_and_spaces_comparable():
    assert rf.normalize("The “SPE”  bit —\n enables") == 'The "SPE" bit - enables'
    assert rf.normalize("ﬁeld") == "field"


def test_sources_are_read_from_the_numbered_context_without_their_headers():
    src = rf.numbered_sources(CTX)
    assert set(src) == {1, 2} and "Source:" not in src[1] and "CPOL=1" in src[2]


def test_a_fact_is_kept_only_with_a_quote_that_is_a_substring_of_its_source():
    raw = [fact(), fact(2, "mode 3 means cpol=1"), fact(7), fact(1, ""), fact(1, "bit not in the text"), fact("x"), {"source": 1}]
    kept, dropped = rf.verify_facts(raw, rf.numbered_sources(CTX))
    assert [f["source"] for f in kept] == [1, 2]  # curly quotes, dashes, spaces and case are normalised
    assert dropped == {"no_source": 2, "empty_quote": 2, "no_quote_match": 1}


def test_quote_must_be_from_the_cited_source_not_from_another():
    kept, dropped = rf.verify_facts([fact(2, "BR[2:0] = 011 gives fPCLK/16")], rf.numbered_sources(CTX))
    assert kept == [] and dropped == {"no_quote_match": 1}


def test_at_most_max_facts_stay_and_claim_and_quote_are_cut():
    src = {1: "word " * 200}
    raw = [fact(1, "word " * 3) for _ in range(5)]
    kept, dropped = rf.verify_facts(raw, src, 3)
    assert len(kept) == 3 and dropped == {"over_limit": 2}
    long_quote = ("word " * 60).strip()
    assert len(rf.verify_facts([fact(1, long_quote)], src)[0][0]["quote"]) <= 150
    assert len(rf.verify_facts([fact(1, "word " * 3, claim="c" * 400)], src)[0][0]["claim"]) <= 120


def test_parse_facts_accepts_an_object_a_list_and_noise():
    assert len(rf.parse_facts(json.dumps({"facts": [{"a": 1}, "x", {"b": 2}]}))) == 2
    assert len(rf.parse_facts('here you go: {"facts": [{"a": 1}]} thanks')) == 1
    assert rf.parse_facts("[{\"a\": 1}]") == [{"a": 1}]
    assert rf.parse_facts("garbage") == [] and rf.parse_facts("") == [] and rf.parse_facts('{"facts": "no"}') == []


def _facts(n):
    return [{"aspect": "a", "claim": f"claim number {i} " + "c" * 40, "value": str(i), "unit": "MHz", "source": 1, "quote": "q" * 120} for i in range(n)]


def test_block_has_the_rule_and_every_fact_with_its_number_value_and_quote():
    block, info = rf.writer_block(_facts(3), 100000)
    assert block.startswith("FACT SHEET.") and "Prefer values from the fact sheet" in block and "never from memory" in block and "values only" not in block and "[n]" in block
    assert block.count("\n- [1] a: claim number") == 3 and "= 2 MHz" in block and '| "' in block
    assert info == {"facts": 3, "shown": 3, "quotes": True, "block_chars": len(block)}


def test_a_long_sheet_loses_its_quotes_first_then_facts_from_the_end():
    facts = _facts(40)
    full, _ = rf.writer_block(facts, 100000)
    room = int(len(full) * 0.7)
    block, info = rf.writer_block(facts, room)
    assert info["quotes"] is False and info["shown"] == 40 and '| "' not in block and len(block) <= room
    tiny, info2 = rf.writer_block(facts, 1500)
    assert 0 < info2["shown"] < 40 and len(tiny) <= 1500 and "claim number 0" in tiny and "claim number 39" not in tiny
    assert rf.writer_block(facts, 100) == ("", {"facts": 40, "shown": 0, "quotes": False, "block_chars": 0})
    assert rf.writer_block([], 100000)[0] == ""


def _run(coro):
    return asyncio.run(coro)


def test_run_fact_sheet_verifies_and_reports_the_counts():
    async def chat(messages, model, provider):
        assert model == "m" and "ASPECTS\n1. registers" in messages[1]["content"] and "[1] Source: https://man7.org/a" in messages[1]["content"]
        return json.dumps({"facts": [fact(), fact(1, "invented")]})

    res = _run(rf.run_fact_sheet(CTX, ["registers"], model="m", provider="ollama", query="q", kind="research_report", chat=chat))
    assert len(res["facts"]) == 1 and res["dropped"] == {"no_quote_match": 1} and res["raw_count"] == 2 and res["error"] is None


def test_run_fact_sheet_never_raises_an_empty_answer_or_an_error_is_recorded():
    async def empty(messages, model, provider):
        return json.dumps({"facts": []})

    async def boom(messages, model, provider):
        raise ConnectionError("ollama down")

    async def slow(messages, model, provider):
        await asyncio.sleep(5)

    r1 = _run(rf.run_fact_sheet(CTX, ["a"], model="m", provider="p", query="q", kind="k", chat=empty))
    r2 = _run(rf.run_fact_sheet(CTX, ["a"], model="m", provider="p", query="q", kind="k", chat=boom))
    r3 = _run(rf.run_fact_sheet(CTX, ["a"], model="m", provider="p", query="q", kind="k", chat=slow, timeout_s=0.2))
    assert r1["facts"] == [] and r1["error"] == "empty"
    assert r2["facts"] == [] and r2["error"].startswith("ConnectionError")
    assert r3["facts"] == [] and r3["error"].startswith("TimeoutError")


def test_flag_default_true_and_limits(monkeypatch):
    monkeypatch.delenv("FACT_SHEET_ENABLED", raising=False)
    assert rf.enabled() is True
    monkeypatch.setenv("FACT_SHEET_ENABLED", "false")
    assert rf.enabled() is False
    monkeypatch.setenv("FACT_SHEET_MAX", "500")
    assert rf.max_facts() == 80
    monkeypatch.setenv("FACT_SHEET_MAX", "bogus")
    assert rf.max_facts() == 40
    monkeypatch.delenv("FACT_SHEET_MAX", raising=False)
    assert rf.max_facts() == 40


def test_report_types_flag(monkeypatch):
    monkeypatch.delenv("FACT_SHEET_ENABLED", raising=False)
    monkeypatch.delenv("FACT_SHEET_REPORT_TYPES", raising=False)
    assert rf.enabled("research_report") and rf.enabled("detailed_report") and not rf.enabled("outline_report")
    monkeypatch.setenv("FACT_SHEET_REPORT_TYPES", "research_report")
    assert rf.enabled("research_report") and not rf.enabled("detailed_report")
    monkeypatch.setenv("FACT_SHEET_ENABLED", "false")
    assert not rf.enabled("research_report")


def _const(text):
    async def chat(messages, model, provider):
        return text
    return chat


def test_truncated_answer_keeps_the_complete_objects_and_says_so():
    f1, f2 = json.dumps(fact(1)), json.dumps(fact(2, "Mode 3 means CPOL=1"))
    cut = '{"facts": [' + f1 + ", " + f2 + ', {"aspect": "reg", "claim": "BR sets the divi'
    got, trunc = rf.parse_facts_ex(cut)
    assert trunc is True and [g["source"] for g in got] == [1, 2]
    got, trunc = rf.parse_facts_ex('{"facts": [' + f1 + "]}")
    assert trunc is False and len(got) == 1
    assert rf.parse_facts_ex("no json at all") == ([], True)
    res = asyncio.run(rf.run_fact_sheet(CTX, ["registers"], model="m", provider="p", query="q", kind="research_report", chat=_const(cut)))
    assert res["truncated"] is True and len(res["facts"]) == 2 and res["error"] is None


def test_distribution_gives_a_subtopic_the_facts_of_its_sources_only():
    main = [rf.verify_facts([fact(1)], rf.numbered_sources(CTX))[0][0], rf.verify_facts([fact(2, "Mode 3 means CPOL=1")], rf.numbered_sources(CTX))[0][0]]
    sub_ctx = "[2] Source: https://example.org/b | Tier: community | Type: other\nTitle: B\nContent: Mode 3 means CPOL=1, CPHA=1.\n"
    d = rf.distribute(main, sub_ctx, "subtopic")
    assert d and [f["source"] for f in d["facts"]] == [2] and d["distributed"] and d["from_main"] == 2
    assert rf.distribute(None, sub_ctx, "x") is None and rf.distribute([], sub_ctx, "x") is None
    assert rf.distribute(main, "[9] Source: https://z | Tier: x | Type: y\nContent: nothing\n", "x")["facts"] == []


def _patches():
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "apply":
            a = node.value.args
            if len(a) >= 4 and all(isinstance(x, ast.Constant) for x in a[1:4]):
                out[a[1].value] = (a[2].value, a[3].value)
    return out


def test_patch_26_calls_before_the_prompt_is_built_and_appends_the_sheet_after_the_coverage_rule():
    p = _patches()
    old_b, new_b = p["patch_26b_fact_sheet_call"]
    assert old_b.split("\n")[0] in new_b
    assert 'if report_type == "subtopic_report":' in old_b  # the anchor is the one in generate_report, not in the introduction
    assert "run_fact_sheet" in new_b and "cfg.smart_llm_model" in new_b and "len(_asp) >= 2" in new_b
    old_c, new_c = p["patch_26c_fact_sheet_prompt"]
    assert old_c in new_c and "_writer_block(_fs[\"facts\"], _room)" in new_c and "- 7000" in new_c and "send_json({\"fact_sheet\"" in new_c
    assert "content'].setdefault('fact_sheets', [])" in p["patch_26d_fact_sheet_branch"][1]


def test_patch_26_puts_the_sheet_right_after_the_context_and_the_profile_instructions_stay_last():
    p = _patches()
    old_a, new_a = p["patch_26b_base_len"]
    assert "_researchlab_directives(instructions, report_type)" in old_a and new_a.startswith("    _base_len = len(content)")
    _, new_c = p["patch_26c_fact_sheet_prompt"]
    assert 'content[:_base_len]' in new_c and 'content[_base_len:]' in new_c and 'content = f"{content}\\n\\n{_blk}"' not in new_c
    # the same composition on a prompt: base (task + context), directives (sections), checklist, coverage
    base, rest = "TASK\n[1] Source: x\nContent: y", "\n\nReporting directives:\n## Parameter Table\n## Gaps\n## Conclusion\n\nCoverage rule"
    block, _ = rf.writer_block([rf.verify_facts([fact(1)], rf.numbered_sources(CTX))[0][0]], 10000)
    out = f"{base[:len(base)]}\n\n{block}{rest}"
    assert out.index("FACT SHEET.") > out.index("Content: y") and out.index("FACT SHEET.") < out.index("## Parameter Table") < out.index("## Conclusion")


def test_patch_26_detailed_builds_one_sheet_at_the_introduction_and_distributes_it():
    p = _patches()
    _, new_e = p["patch_26e_main_fact_sheet"]
    assert "_run_main_fact_sheet(_numbered_ctx, _built, headers, query, config, websocket," in new_e
    _, new_b = p["patch_26b_fact_sheet_call"]
    assert "_fs_distribute(getattr(websocket, \"_researchlab_facts\", None), _numbered_ctx, query)" in new_b
    _, new_d = p["patch_26d_fact_sheet_branch"]
    assert "'fact_distribution'" in new_d
