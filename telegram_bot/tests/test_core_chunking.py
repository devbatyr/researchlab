"""2.1: junk flagged on primary (a), sentence / block chunking (b), mailing-list last and limited (c), patches 22a-22c."""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ck = _load("researchlab_chunking")
rc = _load("researchlab_context")

from app.domain.profiles import get_profile  # noqa: E402

P = get_profile("systems")
TIERS = {k: P[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}
PROSE = "The producer head is advanced with a compare-and-set after the slots are reserved by the thread. "

# the slide of PostgreSQL 9.5 WAL format (FOSDEM-2015-New-WAL-format.pdf) as it is in the context of run vx5z3v7m
SLIDE = """\
# Page 5
Format overview
\u25b6WAL records are written in WAL pages.
\u25b6Each page has a page header
\u25b6pages are stored in 16 MB segments (= files). Segment has a
# Page 12
Per block flags:
#define BKPBLOCK_HAS_IMAGE
0x10
/* block data is an XLo
#define BKPBLOCK_HAS_DATA
0x20
#define BKPBLOCK_WILL_INIT
0x40
/* redo will re-init th
#define BKPBLOCK_SAME_REL
0x80
/* RelFileNode omitted,
# Page 17
Code changes
New format required changes to
\u25b6every function that generates a WAL record,
\u25b6and every REDO routine.
"""


@pytest.fixture(autouse=True)
def _reset_counts():
    ck.take_counts()


# ---- 2.1-a ------------------------------------------------------------------------------------------------------------------


def _chunk(url, title, body):
    return f"Source: {url}\nTitle: {title}\nContent: {body}\n"


def test_a_primary_chunk_under_a_junk_rule_stays_in_the_context_with_a_flag():
    sigs = "Functions\n" + "ssize_t\nrte_ring_function_name\n(unsigned int count)\n" * 14
    assert rc.junk_reason("DPDK: x.h File Reference", sigs) == "doxygen_reference"
    ctx = _chunk("https://man7.org/a", "A", PROSE * 3) + "\n" + _chunk("https://doc.dpdk.org/api/x.html", "DPDK: x.h File Reference", sigs)
    r = rc.build_context(ctx, TIERS, {}, 49152, 4)
    assert "rte_ring_function_name" in r["text"]
    assert r["stats"]["junk_flagged_primary"] == [{"url": "https://doc.dpdk.org/api/x.html", "rule": "doxygen_reference"}]
    assert r["stats"]["dropped"]["junk"] == 0 and r["stats"]["junk_by_rule"] == {}
    chunks = rc.parse_chunks(ctx)[1]
    assert chunks  # the flag lives on the internal chunk dict; check it through the builder's own list of stats only


def test_a_non_primary_junk_chunk_is_still_dropped():
    listing = "\n".join(f"{n}\nint x{n} = {n};" for n in range(100, 130))
    ctx = _chunk("https://man7.org/a", "A", PROSE * 3) + "\n" + _chunk("https://codebrowser.dev/x.c.html", "x.c", listing)
    r = rc.build_context(ctx, TIERS, {}, 49152, 4)
    assert "int x100" not in r["text"] and r["stats"]["junk_flagged_primary"] == []


# ---- 2.1-b ------------------------------------------------------------------------------------------------------------------


def test_b_no_chunk_is_cut_inside_a_sentence():
    text = "\n".join(PROSE * 4 + "Next sentence number %d is here." % i for i in range(12))
    chunks = ck.split_text(text)
    assert len(chunks) > 3 and all(len(c) <= 1000 + 200 for c in chunks)
    assert all(c.rstrip().endswith(".") for c in chunks)
    joined = " ".join(" ".join(c.split()) for c in chunks)
    assert joined == " ".join(text.split())  # nothing lost, nothing duplicated (no overlap)


def test_b_the_wal_slide_is_not_cut_at_xlo():
    """`XLo` is in the PDF text itself (the slide clips the line); the splitter must add no cut of its own inside a line."""
    chunks = ck.split_text(SLIDE)
    assert len(chunks) == 1 and chunks[0].replace("\n", "") == SLIDE.replace("\n", "").rstrip()
    # even with a ceiling far below the slide, lines are not torn: each long line is a unit of its own
    small = ck.split_text(SLIDE, ceiling=50)
    assert "/* block data is an XLo" in "\n".join(small) and "/* redo will re-init th" in "\n".join(small)


def test_b_a_table_of_40_rows_stays_whole():
    """Choice: a table (lines starting with `|`) is one unit and is never torn up to BLOCK_MAX (4000); only a larger one is split by rows."""
    rows = ["| name | value | note |", "|---|---|---|"] + [f"| row{i} | {i * 7} | description of the row number {i} |" for i in range(38)]
    text = "Intro sentence of the table. " + "\n" + "\n".join(rows) + "\nClosing sentence."
    assert len(rows) == 40 and len("\n".join(rows)) < ck.BLOCK_MAX
    chunks = ck.split_text(text)
    holders = [c for c in chunks if "| row0 |" in c]
    assert len(holders) == 1 and all(r in holders[0] for r in rows)


def test_b_a_table_above_block_max_is_split_by_rows_with_the_header_repeated():
    rows = ["| name | value |", "|---|---|"] + [f"| row{i} | {'v' * 60} |" for i in range(120)]
    chunks = ck.split_text("\n".join(rows))
    assert len(chunks) > 1 and all(c.startswith("| name | value |\n|---|---|") for c in chunks)
    assert all(c.splitlines()[-1].endswith("|") for c in chunks)
    assert ck.take_counts()["blocks_split"] == 1


def test_b_a_code_block_is_not_cut():
    code = "```c\n" + "\n".join(f"int x{i} = compute({i});  /* a statement of the function body */" for i in range(14)) + "\n```"
    chunks = ck.split_text("Before the code we describe the function. " * 5 + "\n" + code + "\nAfter the code.")
    holders = [c for c in chunks if "int x0 " in c]
    assert len(holders) == 1 and code in holders[0]


def test_b_a_list_is_not_cut():
    items = [f"- item {i} of the list explains one flag of the structure in some detail" for i in range(20)]
    chunks = ck.split_text("The flags are:\n" + "\n".join(items) + "\nThat is all.")
    holders = [c for c in chunks if "- item 0 " in c]
    assert len(holders) == 1 and all(i in holders[0] for i in items)


def test_b_a_sentence_above_2000_characters_is_cut_at_the_ceiling_and_counted():
    sentence = "word " * 500  # 2500 characters, no sentence end
    chunks = ck.split_text(sentence.strip() + ".")
    assert len(chunks) == 3 and all(len(c) <= 1000 for c in chunks[:2])
    assert ck.take_counts()["hard_cut"] == 2


def test_b_a_sentence_between_1000_and_2000_stays_whole():
    sentence = ("word " * 300).strip() + "."
    assert ck.split_text(sentence) == [sentence] and ck.take_counts()["hard_cut"] == 0


def test_b_abrupt_end_measure():
    assert not ck.abrupt_end("A sentence.") and not ck.abrupt_end("Header:") and not ck.abrupt_end("f(x)")
    assert not ck.abrupt_end("text\n| a | b |") and not ck.abrupt_end("text\n- item") and not ck.abrupt_end("```c\nx\n```")
    assert ck.abrupt_end("a sentence that stops in the mid") and ck.abrupt_end("/* block data is an XLo")


def test_b_the_builder_reports_the_share_of_abrupt_chunks_and_the_hard_cuts():
    ck.split_text("word " * 500)
    ctx = _chunk("https://man7.org/a", "A", PROSE * 3) + "\n" + _chunk("https://man7.org/b", "B", PROSE * 2 + "and it stops in the mid")
    r = rc.build_context(ctx, TIERS, {}, 49152, 4)
    assert r["stats"]["before"]["abrupt_ends"] == 1 and r["stats"]["before"]["abrupt_end_share"] == 0.5
    assert r["stats"]["after"]["abrupt_end_share"] == 0.5
    assert r["stats"]["chunks_hard_cut"] == 2


# ---- 2.1-c ------------------------------------------------------------------------------------------------------------------

LWN = "https://lwn.net/Articles/879724"
LWN_TITLE = "Zero-copy network transmission with io_uring [LWN.net]"


def _lwn(n=1):
    return "\n".join(_chunk(LWN, LWN_TITLE, f"[PATCH] TX_CTX and SENDZC are proposed here, part {i}. " + PROSE * 2) for i in range(n))


def test_c_mailing_list_goes_last_in_the_budget_even_when_its_tier_is_higher():
    ctx = _lwn() + "\n" + _chunk("https://example.com/post", "A post", PROSE * 3)
    r = rc.build_context(ctx, {**TIERS, "primary_domains": ["lwn.net"]}, {}, 49152, 4)
    urls = [ln.split(" ")[2] for ln in r["text"].splitlines() if ln.startswith("[")]
    assert urls == ["https://example.com/post", LWN]


def test_c_header_says_the_proposal_may_not_be_merged():
    mail = _chunk("https://mails.dpdk.org/archives/dev/2019-January/123477.html", "[dpdk-dev] [PATCH v2 2/5] ring: add a non-blocking implementation", PROSE * 2)
    r = rc.build_context(mail, TIERS, {}, 49152, 4)
    assert "| Type: mailing-list (proposal, may not be merged)" in r["text"]


@pytest.mark.parametrize("url,title", [("https://lwn.net/Articles/776703", "Ringing in a new asynchronous I/O API [LWN.net]"), (LWN, LWN_TITLE)])
def test_r211_lwn_articles_are_weak_with_their_own_header(url, title):
    docs = _chunk("https://man7.org/linux/man-pages/man2/io_uring_enter.2.html", "io_uring_enter(2) - Linux manual page", PROSE * 3)
    ctx = _chunk(url, title, PROSE * 2) + "\n" + _chunk(url, title, "second part. " + PROSE * 2) + "\n" + docs
    r = rc.build_context(ctx, TIERS, {}, 49152, 4, "intro", "introduction", rc.RunTypes())
    heads = [ln for ln in r["text"].splitlines() if ln.startswith("[")]
    assert heads[0].startswith("[1] Source: https://man7.org") and heads[1].endswith("| Type: article (may describe unmerged proposals)")
    assert r["text"].count("second part") == 0 and r["stats"]["dropped"]["weak_limit"] == 1  # last, and one weak chunk per run with docs
    assert r["stats"]["weak_chunks"]["in_context"] == 1


def test_r211_lwn_article_without_docs_keeps_its_chunks():
    r = rc.build_context(_chunk(LWN, LWN_TITLE, PROSE * 2) + "\n" + _chunk(LWN, LWN_TITLE, "second part. " + PROSE * 2), TIERS, {}, 49152, 4)
    assert "second part" in r["text"] and "Type: article" in r["text"]


def test_c_with_docs_on_the_topic_only_one_weak_chunk_per_run():
    docs = _chunk("https://man7.org/linux/man-pages/man2/io_uring_enter.2.html", "io_uring_enter(2) - Linux manual page", PROSE * 3)
    types = rc.RunTypes()
    first = rc.build_context(docs + "\n" + _lwn(3), TIERS, {}, 49152, 4, "intro", "introduction", types)
    assert first["text"].count("part ") == 1 and first["stats"]["dropped"]["weak_limit"] == 2
    assert first["stats"]["weak_chunks"] == {"in_context": 1, "run_total": 1, "has_docs_or_source": True}
    later = rc.build_context(docs + "\n" + _lwn(2), TIERS, {}, 49152, 4, "sub", "subtopic_report", types)
    assert "part " not in later["text"] and later["stats"]["weak_chunks"]["in_context"] == 0


def test_c_without_docs_or_source_the_weak_chunks_stay():
    r = rc.build_context(_lwn(3) + "\n" + _chunk("https://example.com/post", "A post", PROSE * 3), TIERS, {}, 49152, 4)
    assert r["text"].count("part ") >= 2 and r["stats"]["dropped"]["weak_limit"] == 0


def test_c_weak_chunks_are_the_first_to_go_when_the_budget_is_short():
    docs = _chunk("https://man7.org/a", "A", PROSE * 3)
    r = rc.build_context(_lwn() + "\n" + docs, TIERS, {}, len(docs) + 150, 4)
    assert "lwn.net" not in r["text"] and r["stats"]["dropped"]["budget"] == 1


# ---- patches 22a-22c --------------------------------------------------------------------------------------------------------


def _patch_bodies():
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "apply":
            args = node.value.args
            if all(isinstance(a, ast.Constant) for a in args[1:4]):
                out[args[1].value] = (args[2].value, args[3].value)
    return out


@pytest.mark.parametrize("pid", ["patch_23b_tavily_raw_request", "patch_23c_tavily_raw_keep", "patch_23d_scraper_raw_fallback"])
def test_patch_23_has_an_anchor_and_a_replacement_that_keeps_it(pid):
    old, new = _patch_bodies()[pid]
    assert old.strip() and new != old and ("raw" in new)
    if pid == "patch_23d_scraper_raw_fallback":
        assert new.startswith(old)  # appended after the cache wrapper, so patch 21f stays idempotent


@pytest.mark.parametrize("pid,ctor", [("patch_22b_context_splitter", "SearchAPIRetriever"), ("patch_22c_written_splitter", "SectionRetriever")])
def test_patch_22_replaces_the_splitter_once_and_is_idempotent(pid, ctor, tmp_path):
    old, new = _patch_bodies()[pid]
    assert "RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)" in old and "make_splitter()" in new and ctor in old and ctor in new
    src = "class A:\n    def f(self):\n" + old + "pages=self.documents)\n"
    patched = src.replace(old, new, 1)
    assert "RecursiveCharacterTextSplitter(" not in patched and old not in patched
    assert new in patched  # a second run finds `new` and stops (apply: "Already applied")
    ast.parse(patched.replace("pages=self.documents)", "pages=self.documents)"))


# ---- R-2.1.2: cuts inside a sentence ----------------------------------------------------------------------------------------


def test_r212_cut_between_sentences_is_not_inside_a_sentence():
    text = "\n".join(PROSE * 4 + "Next sentence number %d is here." % i for i in range(12))
    ck.take_counts()
    chunks = ck.split_text(text)
    c = ck.take_counts()
    assert c["cuts"] == len(chunks) - 1 > 0 and c["cuts_inside_sentence"] == 0


def test_r212_hard_cut_of_a_long_sentence_is_inside_a_sentence():
    ck.take_counts()
    ck.split_text("word " * 500)
    c = ck.take_counts()
    assert c["cuts"] == 2 and c["cuts_inside_sentence"] == 2


def test_r212_cut_between_page_lines_is_not_inside_a_paragraph():
    ck.take_counts()
    ck.split_text("\n".join(f"line {i} without a full stop " * 8 for i in range(20)))
    c = ck.take_counts()
    assert c["cuts"] > 0 and c["cuts_inside_sentence"] == 0  # the next text is in another paragraph (another line)


def test_r212_builder_reports_cuts_and_share():
    ck.take_counts()
    ck.split_text("word " * 500)
    r = rc.build_context(_chunk("https://man7.org/a", "A", PROSE * 3), TIERS, {}, 49152, 4)
    s = r["stats"]
    assert s["chunk_cuts"] == 2 and s["cuts_inside_sentence"] == 2 and s["cuts_inside_sentence_share"] == 1.0


# ---- 2.1-d: ceiling of a detailed-report subtopic ---------------------------------------------------------------------------


def test_d_subtopic_budget_is_lower_and_the_others_keep_the_common_one(monkeypatch):
    assert rc.budget_for("subtopic_report", 49152, 40000) == 40000
    assert rc.budget_for("subtopic_report", 30000, 40000) == 30000
    assert rc.budget_for("subtopic_report", 49152, 0) == 49152
    assert rc.budget_for("introduction", 49152, 40000) == rc.budget_for("conclusion", 49152, 40000) == rc.budget_for("research_report", 49152, 40000) == 49152
    ctx = "\n".join(_chunk(f"https://man7.org/p{i}", "T", f"Page {i}. " + PROSE * 4) for i in range(30))
    monkeypatch.setenv("DETAILED_SUBTOPIC_CONTEXT_CHARS", "6000")
    sub = rc.build_context(ctx, TIERS, {}, 49152, 4, "q", "subtopic_report")
    intro = rc.build_context(ctx, TIERS, {}, 49152, 4, "q", "introduction")
    assert sub["stats"]["budget_chars"] == 6000 and len(sub["text"]) <= 6000 < len(intro["text"])


# ---- 2.1-g: Tavily raw_content as the fallback --------------------------------------------------------------------------------

raw = _load("researchlab_raw")


def _extract(content):
    async def orig(self, link, session):
        return {"url": link, "raw_content": content, "image_urls": [], "title": "t"}

    return raw.wrap_raw_fallback(orig)


def _run(coro):
    import asyncio

    return asyncio.run(coro)


def test_g_raw_content_replaces_an_empty_scrape_and_is_recorded(monkeypatch):
    raw.take_fallbacks()
    raw.remember([{"url": "https://www.st.com/x", "raw_content": "# RM0090\n" + "text " * 80}, {"url": "https://a.org/short", "raw_content": "tiny"}])
    out = _run(_extract(None)(None, "https://www.st.com/x", None))
    assert out["raw_content"].startswith("# RM0090") and out["title"] == "t"
    assert _run(_extract(None)(None, "https://a.org/short", None))["raw_content"] is None  # below the scraper's own minimum
    used = raw.take_fallbacks()
    assert [(u["host"], u["reason"]) for u in used] == [("www.st.com", "scraper_empty")]
    r = rc.build_context(_chunk("https://man7.org/a", "A", PROSE * 3), TIERS, {}, 49152, 4)
    assert r["stats"]["raw_fallback"] == []  # taken above


def test_g_a_scraped_page_is_left_alone_and_a_replay_has_no_raw_text():
    raw.take_fallbacks()
    raw.remember([{"url": "https://a.org/p", "raw_content": "x" * 300}])
    assert _run(_extract("scraped text")(None, "https://a.org/p", None))["raw_content"] == "scraped text"
    assert _run(_extract(None)(None, "https://never-searched.org/p", None))["raw_content"] is None  # nothing stored: replay
    assert raw.take_fallbacks() == []


def test_g_raw_text_is_capped_and_the_mode_comes_from_env(monkeypatch):
    raw.remember([{"url": "https://a.org/big", "raw_content": "y" * 400000}])
    assert len(_run(_extract(None)(None, "https://a.org/big", None))["raw_content"]) == raw.RAW_MAX_CHARS
    for v, want in (("markdown", "markdown"), ("text", "text"), ("off", False), ("", False), ("bogus", False)):
        monkeypatch.setenv("TAVILY_RAW_FALLBACK", v)
        assert raw.raw_mode() == want
    monkeypatch.delenv("TAVILY_RAW_FALLBACK")
    assert raw.raw_mode() is False
