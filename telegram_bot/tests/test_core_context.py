"""Wave 2, MP-11 / MP-21: the core copy of source_meta, the context builder and the patches 17a-17h.

The builder (scripts/core_ext/researchlab_context.py) is a pure module; the patches are applied to small stand-ins of the
core files, twice, to check that they apply and are idempotent.
"""

import ast
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
_spec = importlib.util.spec_from_file_location("researchlab_context", EXT / "researchlab_context.py")
assert _spec and _spec.loader
rc = importlib.util.module_from_spec(_spec)
sys.modules["researchlab_context"] = rc
_spec.loader.exec_module(rc)

from app.domain.profiles import get_profile  # noqa: E402

P = get_profile("systems")
TIERS = {k: P[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}


def test_core_copy_of_source_meta_is_the_bot_module_verbatim():
    from app.domain import source_meta

    bot = Path(source_meta.__file__).read_text(encoding="utf-8")
    core = (EXT / "researchlab_source_meta.py").read_text(encoding="utf-8")
    assert core == bot, "scripts/core_ext/researchlab_source_meta.py must be a copy of telegram_bot/app/domain/source_meta.py"


def chunk(url, title="T", body=None, lead=""):
    return f"{lead}Source: {url}\nTitle: {title}\nContent: {body or 'text of ' + url + ' ' * 3 + 'x' * 120}\n"


def build(*chunks, budget=49152, k=4, registry=None, tiers=TIERS):
    return rc.build_context("\n".join(chunks), tiers, registry if registry is not None else {}, budget, k, "label", "research_report")


def headers(text):
    return [ln for ln in text.splitlines() if ln.startswith("[") and "] Source: " in ln]


def test_header_has_tier_type_and_optional_version():
    r = build(
        chunk("https://man7.org/linux/man-pages/man2/eventfd.2.html", "eventfd(2) - Linux manual page"),
        chunk("https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html", "Ring Library 21.02.0 documentation"),
        chunk("https://example.com/post", "A post"),
    )
    h = headers(r["text"])
    assert h[0] == "[1] Source: https://man7.org/linux/man-pages/man2/eventfd.2.html | Tier: primary | Type: docs"
    assert h[1] == "[2] Source: https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html | Tier: primary | Type: docs | Version: 21.02"
    assert h[2] == "[3] Source: https://example.com/post | Tier: community | Type: other"


def test_mailing_list_header_says_it_is_a_proposal():
    """R-1.2: the model ignored a bare `Type: mailing-list`."""
    r = build(chunk("https://mails.dpdk.org/archives/dev/2019-January/123477.html", "[dpdk-dev] [PATCH v2 2/5] ring: add a non-blocking implementation"))
    assert "| Type: mailing-list (proposal, may not be merged) | Version: 2019" in r["text"]


def test_an_explicit_old_marker_is_always_dropped_with_a_null_kept_url():
    """R-1.3: DPDK < 17 and PostgreSQL < 14 go out even when no newer copy of the page is in the context."""
    r = build(
        chunk("http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html", "Ring Library 16.04.0 documentation"),
        chunk("https://www.postgresql.org/docs/8.1/runtime-config-wal.html", "PostgreSQL: Documentation: 8.1: WAL"),
        chunk("https://www.postgresql.org/docs/16/other.html", "PostgreSQL: Documentation: 16: Other"),
    )
    assert [ln.split("Source: ")[1].split(" | ")[0] for ln in headers(r["text"])] == ["https://www.postgresql.org/docs/16/other.html"]
    assert "(old)" not in r["text"]
    assert {(d["url"], d["kept_url"]) for d in r["dropped_old_versions"]} == {
        ("http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html", None),
        ("https://www.postgresql.org/docs/8.1/runtime-config-wal.html", None),
    }


def test_readthedocs_dpdk_is_the_same_document_as_the_dpdk_guides():
    r = build(
        chunk("http://dpdk.readthedocs.org/en/v17.11/prog_guide/ring_lib.html", "Ring Library 17.11.0 documentation"),
        chunk("https://doc.dpdk.org/guides/prog_guide/ring_lib.html", "Ring Library 26.07.0 documentation"),
    )
    assert [ln.split("Source: ")[1].split(" | ")[0] for ln in headers(r["text"])] == ["https://doc.dpdk.org/guides/prog_guide/ring_lib.html"]
    assert r["dropped_old_versions"] == [{"url": "http://dpdk.readthedocs.org/en/v17.11/prog_guide/ring_lib.html", "version": "17.11",
                                          "kept_url": "https://doc.dpdk.org/guides/prog_guide/ring_lib.html"}]


def test_source_type_is_decided_once_per_run_and_is_the_same_in_every_context():
    """R-1.1: the first context decides (title + all chunks of the URL there); the introduction, subtopics, ... reuse it."""
    url = "https://lwn.net/Articles/879724"
    title = "Zero-copy network transmission with io_uring [LWN.net]"
    types: dict = {}
    first = rc.build_context(chunk(url, title, body="the third RFC posting of the patch set " + "a" * 100), TIERS, {}, 49152, 4, "intro", "introduction", types)
    later = rc.build_context(chunk(url, title, body="plain article text " + "b" * 100), TIERS, {}, 49152, 4, "sub", "subtopic_report", types)
    assert "Type: article" in first["text"] and "Type: article" in later["text"]
    assert types == {url: "mailing-list"}  # the registry keeps the type of source_meta; the header shows LWN articles as `article` (R-2.1.1)
    # the other way round: decided as `other` first (registry), stays so in the registry although a later chunk mentions an RFC
    types2: dict = {}
    a = rc.build_context(chunk(url, title, body="plain article text " + "b" * 100), TIERS, {}, 49152, 4, "intro", "introduction", types2)
    b = rc.build_context(chunk(url, title, body="the third RFC posting of the patch set " + "a" * 100), TIERS, {}, 49152, 4, "sub", "subtopic_report", types2)
    assert types2 == {url: "other"} and "Type: article" in a["text"] and "Type: article" in b["text"]  # header: LWN articles are `article`
    # without a registry each context decides by itself (the old behaviour, used by tools)
    assert "mailing-list" not in rc.build_context(chunk(url, title, body="plain " + "b" * 100), TIERS, {}, 49152, 4)["text"]


def test_only_the_newest_version_of_a_document_stays_and_the_rest_is_listed():
    r = build(
        chunk("https://doc.dpdk.org/api-1.7/rte__ring_8h.html", "DPDK: rte_ring.h"),
        chunk("https://doc.dpdk.org/api/rte__ring_8h.html", "DPDK: rte_ring.h"),
        chunk("https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html", "Ring 21.02.0 documentation"),
        chunk("https://doc.dpdk.org/guides-25.11/prog_guide/ring_lib.html", "Ring 25.11.4 documentation"),
        chunk("https://www.postgresql.org/docs/8.1/runtime-config-wal.html", "PostgreSQL: Documentation: 8.1: WAL"),
        chunk("https://www.postgresql.org/docs/current/runtime-config-wal.html", "PostgreSQL: Documentation: 18: WAL"),
    )
    kept = {ln.split(" | ")[0].split("Source: ")[1] for ln in headers(r["text"])}
    assert kept == {
        "https://doc.dpdk.org/api/rte__ring_8h.html",
        "https://doc.dpdk.org/guides-25.11/prog_guide/ring_lib.html",
        "https://www.postgresql.org/docs/current/runtime-config-wal.html",
    }
    dropped = {d["url"]: d for d in r["dropped_old_versions"]}
    assert dropped["https://doc.dpdk.org/api-1.7/rte__ring_8h.html"] == {
        "url": "https://doc.dpdk.org/api-1.7/rte__ring_8h.html", "version": "1.7", "kept_url": "https://doc.dpdk.org/api/rte__ring_8h.html"}
    assert dropped["https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html"]["kept_url"].endswith("guides-25.11/prog_guide/ring_lib.html")
    assert len(dropped) == 3 and r["stats"]["dropped"]["old_versions"] == 3


def test_equal_versions_and_unrelated_documents_are_kept():
    r = build(chunk("https://doc.dpdk.org/api/a.html"), chunk("https://doc.dpdk.org/api/b.html"), chunk("https://doc.dpdk.org/guides-21.02/prog_guide/c.html"))
    assert len(headers(r["text"])) == 3 and r["dropped_old_versions"] == []


def test_order_is_tier_then_newer_version_then_url_and_never_random():
    urls = ["https://zeta.example.com/a", "https://alpha.example.com/a", "https://lwn.net/Articles/1", "https://man7.org/x",
            "https://doc.dpdk.org/guides-21.02/p/a.html", "https://doc.dpdk.org/guides-25.11/p/b.html", "https://www.youtube.com/watch?v=1"]
    expected = [
        "https://doc.dpdk.org/guides-25.11/p/b.html",  # primary, newer version first
        "https://doc.dpdk.org/guides-21.02/p/a.html",
        "https://man7.org/x",  # primary, no version = newest... (see below)
    ]
    r = build(*[chunk(u) for u in urls])
    got = [ln.split("Source: ")[1].split(" | ")[0] for ln in headers(r["text"])]
    tiers = [ln.split("Tier: ")[1].split(" | ")[0] for ln in headers(r["text"])]
    assert tiers == ["primary", "primary", "primary", "community", "community", "deny", "secondary"]  # the LWN article (secondary) is weak: last
    assert got[0] == "https://man7.org/x"  # unversioned counts as the newest
    assert got[1:3] == expected[:2]
    assert got[3:5] == ["https://alpha.example.com/a", "https://zeta.example.com/a"]
    again = build(*[chunk(u) for u in reversed(urls)])
    assert [ln.split(" | ")[0].split("Source: ")[1] for ln in headers(again["text"])] == got  # independent of the input order


def test_at_most_k_chunks_per_url_in_page_order():
    url = "https://man7.org/a"
    r = build(*[chunk(url, body=f"part {i} " + "y" * 100) for i in range(7)], k=4)
    body = r["text"]
    assert [f"part {i} " in body for i in range(7)] == [True] * 4 + [False] * 3
    assert r["stats"]["dropped"]["per_source_limit"] == 3
    assert r["stats"]["after"]["max_chunks_per_url"] == 4 and r["stats"]["before"]["max_chunks_per_url"] == 7


def test_budget_takes_whole_chunks_and_never_cuts_one():
    chunks = [chunk(f"https://man7.org/{i}", body=f"BODY{i} " + "z" * 500) for i in range(30)]
    r = build(*chunks, budget=4000)
    assert len(r["text"]) <= 4000
    for i in range(30):
        present = f"BODY{i} " in r["text"]
        if present:  # a chunk is either whole or absent
            assert r["text"].count("z" * 500) >= 1 and f"BODY{i} " + "z" * 500 in r["text"]
    kept = len(headers(r["text"]))
    assert 0 < kept < 30 and r["stats"]["dropped"]["budget"] == 30 - kept
    assert [ln for ln in r["text"].splitlines() if ln.startswith("[")][0].startswith("[1] ")
    # the budget is filled in order (same tier: by URL): the kept ones are the first of the order
    order = sorted(range(30), key=lambda i: f"https://man7.org/{i}")
    assert all(f"BODY{i} " in r["text"] for i in order[:kept]) and not any(f"BODY{i} " in r["text"] for i in order[kept:])


def test_a_single_chunk_larger_than_the_budget_is_still_sent_whole():
    r = build(chunk("https://man7.org/a", body="q" * 3000), budget=1000)
    assert "q" * 3000 in r["text"]


def test_identical_chunks_once_and_repeated_paragraphs_cut_from_the_second_copy():
    line = "The producer head is advanced with a compare-and-set before the objects are copied into the ring."
    r = build(
        chunk("https://man7.org/a", body=f"{line}\nunique line one of a with enough characters to count as a paragraph.\n" + "k" * 60),
        chunk("https://man7.org/a", body=f"{line}\nunique line one of a with enough characters to count as a paragraph.\n" + "k" * 60),
        chunk("https://man7.org/b", body=f"  {line.upper()}  \nsecond page has its own text that is long enough to be kept as is, and then some more words to pass the empty-chunk rule."),
    )
    assert r["stats"]["dropped"]["duplicate_chunks"] == 1
    assert r["text"].lower().count(line.lower()) == 1
    assert r["stats"]["dropped"]["duplicate_paragraphs"] == 1 and r["stats"]["after"]["dup_paragraphs"] == 0
    assert r["stats"]["before"]["dup_paragraphs"] >= 2
    assert "second page has its own text" in r["text"]


def test_chunk_left_without_content_after_dedup_is_dropped():
    line = "A line that is long enough to be a paragraph and is repeated verbatim in two different pages."
    r = build(chunk("https://man7.org/a", "T1", body=line), chunk("https://man7.org/b", "T2", body=line))
    assert len(headers(r["text"])) == 1 and r["stats"]["dropped"]["empty_after_dedup"] == 1


def test_numbers_are_run_wide_and_chunks_of_a_url_share_one_header():
    reg: dict = {}
    r1 = build(chunk("https://man7.org/a"), chunk("https://man7.org/a", body="second chunk " + "w" * 80), chunk("https://lwn.net/Articles/2"), registry=reg)
    assert len(headers(r1["text"])) == 2 and "second chunk" in r1["text"]
    r2 = build(chunk("https://lwn.net/Articles/2"), chunk("https://man7.org/new"), registry=reg)
    # same numbers as in the first context for a URL seen before; the primary tier goes first
    assert [ln.split(" | ")[0] for ln in headers(r2["text"])] == ["[3] Source: https://man7.org/new", "[2] Source: https://lwn.net/Articles/2"]


def test_leading_space_headers_of_later_subqueries_are_chunks_too():
    text = chunk("https://man7.org/a") + chunk("https://man7.org/b", lead=" ")
    assert [c["url"] for c in rc.parse_chunks(text)[1]] == ["https://man7.org/a", "https://man7.org/b"]


def test_lwn_type_is_decided_once_per_url_from_all_its_chunks():
    r = build(
        chunk("https://lwn.net/Articles/879724", "Zero-copy network transmission with io_uring [LWN.net]", body="intro text " + "a" * 100),
        chunk("https://lwn.net/Articles/879724", "Zero-copy network transmission with io_uring [LWN.net]", body="the third RFC posting of the patch set " + "b" * 100),
    )
    assert headers(r["text"]) == ["[1] Source: https://lwn.net/Articles/879724 | Tier: secondary | Type: article (may describe unmerged proposals)"]


def test_context_without_source_headers_is_returned_with_the_old_slice():
    r = rc.build_context("plain text " * 100, TIERS, {}, 50, 4)
    assert r["built"] is False and r["stats"] is None and r["text"] == ("plain text " * 100)[:50]
    assert rc.build_context(["a", "b"], TIERS, {}, 0, 4)["text"] == "a\n\nb"


def test_local_documents_go_first_as_primary_documents():
    """MP-61 / B5-4: a local document is a primary source of type document; it goes before the web (the numbers [1..k] come first)."""
    r = build(chunk("https://man7.org/a"), chunk("my-docs/notes.md"))
    assert headers(r["text"])[0] == "[1] Source: my-docs/notes.md | Tier: primary | Type: document"


def test_without_profile_tiers_every_web_source_is_community_and_stats_are_reported():
    r = build(chunk("https://man7.org/a"), tiers=None)
    assert "Tier: community" in r["text"]
    s = r["stats"]
    assert set(s) >= {"label", "kind", "before", "after", "dropped", "budget_chars", "max_chunks_per_source"}
    assert s["before"]["chunks"] == 1 and s["after"]["urls"] == 1


# ---- the patches 17a-17h ----------------------------------------------------------------------------------------------------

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


@pytest.mark.parametrize("patch_id", [
    "patch_17b_build_helper", "patch_17c_report_context_build", "patch_17d_report_stats_send", "patch_17e_intro_signature",
    "patch_17f_intro_context_build", "patch_17g_intro_headers", "patch_17h_context_stats_branch",
])
def test_patch_17_anchors_differ_from_replacements_and_the_replacement_is_new(patch_id):
    old, new = _args(patch_id)
    assert old and new and old != new


def test_patch_17_applies_once_and_is_idempotent(tmp_path):
    apply = _apply_fn()
    rg = tmp_path / "report_generation.py"
    rg.write_text("X = 1\n" + _args("patch_17b_build_helper")[0] + _args("patch_17c_report_context_build")[0]
                  + _args("patch_17d_report_stats_send")[0] + _args("patch_17e_intro_signature")[0]
                  + _args("patch_17f_intro_context_build")[0], encoding="utf-8")
    for pid in ("patch_17b_build_helper", "patch_17c_report_context_build", "patch_17d_report_stats_send",
                "patch_17e_intro_signature", "patch_17f_intro_context_build"):
        old, new = _args(pid)
        apply(str(rg), pid, old, new, add_marker=pid != "patch_17b_build_helper")
    once = rg.read_text(encoding="utf-8")
    for pid in ("patch_17b_build_helper", "patch_17c_report_context_build", "patch_17d_report_stats_send",
                "patch_17e_intro_signature", "patch_17f_intro_context_build"):
        old, new = _args(pid)
        apply(str(rg), pid, old, new, add_marker=pid != "patch_17b_build_helper")
    assert rg.read_text(encoding="utf-8") == once
    assert "_researchlab_build(context, headers" in once and "headers=None" in once and "context_stats" in once


def test_patch_17h_branch_keeps_the_neighbour_patches_idempotent(tmp_path):
    """17h goes before the source_map branch (15c) and must not break 15c's own idempotency check."""
    apply = _apply_fn()
    f = tmp_path / "server_utils.py"
    old15c, new15c = _args("patch_15c_source_map_branch")
    f.write_text("        else:\n            pass\n" + old15c, encoding="utf-8")
    apply(str(f), "patch_15c_source_map_branch", old15c, new15c, add_marker=False)
    old17, new17 = _args("patch_17h_context_stats_branch")
    apply(str(f), "patch_17h_context_stats_branch", old17, new17)
    state = f.read_text(encoding="utf-8")
    apply(str(f), "patch_15c_source_map_branch", old15c, new15c, add_marker=False)
    apply(str(f), "patch_17h_context_stats_branch", old17, new17)
    assert f.read_text(encoding="utf-8") == state
    assert state.count("'source_map' in data") == 1 and state.count("'context_stats' in data") == 1
