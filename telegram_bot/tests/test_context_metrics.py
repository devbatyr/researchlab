"""scripts/context_metrics.py (wave 2, PW-0.3): chunk parsing in both header formats and the run metrics."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("context_metrics", ROOT / "scripts" / "context_metrics.py")
assert _spec and _spec.loader
cm = importlib.util.module_from_spec(_spec)
sys.modules["context_metrics"] = cm
_spec.loader.exec_module(cm)

LINE = "The producer head is advanced with a compare-and-set before the objects are copied into the ring."


def chunk(url, title, body="", n=None, extra=""):
    head = f"[{n}] Source: {url}" if n else f"Source: {url}"
    return f"{head}\nTitle: {title}\nContent: {body or 'filler text of this chunk ' + url}{extra}"


def ctx(*chunks):
    return "\n\n".join(chunks)


SYSTEMS = cm.get_profile("systems")


def analyze(context, source_map=None, budget=49152):
    return cm.analyze_context(context, SYSTEMS, {}, source_map or {}, budget)


def test_parses_the_old_and_the_numbered_header_format():
    old = ctx(chunk("https://man7.org/a", "A"), chunk("https://lwn.net/Articles/1", "B"))
    new = ctx(chunk("https://man7.org/a", "A", n=1), chunk("https://lwn.net/Articles/1", "B", n=2))
    for text in (old, new):
        got = cm.parse_chunks(text)
        assert [c["url"] for c in got] == ["https://man7.org/a", "https://lwn.net/Articles/1"]
        assert [c["title"] for c in got] == ["A", "B"]
        assert "filler text" in got[0]["text"]
    assert [c["n"] for c in cm.parse_chunks(new)] == [1, 2]
    assert [c["n"] for c in cm.parse_chunks(old)] == [None, None]


def test_source_word_inside_a_chunk_does_not_split_it():
    text = chunk("https://man7.org/a", "A", "first\nSource: of the problem is a race\nsecond")
    assert len(cm.parse_chunks(text)) == 1


def test_numbers_come_from_the_header_then_the_map_then_the_order_of_appearance():
    a, b = "https://man7.org/a", "https://lwn.net/Articles/1"
    m = analyze(ctx(chunk(a, "A", n=7), chunk(b, "B", n=9)))
    assert [c["n"] for c in m["chunk_list"]] == [7, 9]
    m = analyze(ctx(chunk(a, "A"), chunk(b, "B"), chunk(a, "A")), source_map={"4": a, "5": b})
    assert [c["n"] for c in m["chunk_list"]] == [4, 5, 4]
    m = analyze(ctx(chunk(b, "B"), chunk(a, "A"), chunk(b, "B")))
    assert [c["n"] for c in m["chunk_list"]] == [1, 2, 1]


def test_tier_type_and_shares_are_weighted_by_characters():
    context = ctx(
        chunk("https://man7.org/linux/man-pages/man2/eventfd.2.html", "eventfd(2) - Linux manual page", "x" * 300),
        chunk("https://github.com/torvalds/linux/blob/master/fs/eventfd.c", "eventfd.c", "y" * 100),
        chunk("https://www.youtube.com/watch?v=1", "video", "z" * 100),
        chunk("https://example.com/blog/post", "a post", "w" * 100),
    )
    m = analyze(context)
    assert [c["tier"] for c in m["chunk_list"]] == ["primary", "secondary", "deny", "community"]
    assert [c["type"] for c in m["chunk_list"]] == ["docs", "source", "other", "blog"]
    assert m["primary_share"] == pytest.approx(m["tier_share"]["primary"])
    total = sum(c["chars"] for c in m["chunk_list"])
    assert m["primary_share"] == pytest.approx(m["chunk_list"][0]["chars"] / total, abs=1e-3)
    assert sum(m["tier_share"].values()) == pytest.approx(1.0, abs=1e-3)
    assert (m["deny_chunks"], m["sources"], m["chunks"]) == (1, 4, 4)
    assert m["deny_chars"] == m["chunk_list"][2]["chars"]


def test_stale_versions_are_relative_to_the_same_document_and_explicit_old_markers():
    context = ctx(
        chunk("https://doc.dpdk.org/api-1.7/rte__ring_8h.html", "DPDK: rte_ring.h File Reference"),
        chunk("https://doc.dpdk.org/api/rte__ring_8h.html", "DPDK: rte_ring.h File Reference"),
        chunk("https://www.postgresql.org/docs/8.1/runtime-config-wal.html", "PostgreSQL: Documentation: 8.1: WAL"),
        chunk("https://www.postgresql.org/docs/current/runtime-config-wal.html", "PostgreSQL: Documentation: 18: WAL"),
        chunk("https://www.postgresql.org/docs/16/other.html", "PostgreSQL: Documentation: 16: Other"),  # alone, supported: not stale
        chunk("http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html", "Ring Library 16.04.0 documentation"),  # alone, old marker
    )
    m = analyze(context)
    assert [c["stale"] for c in m["chunk_list"]] == [True, False, True, False, False, True]
    assert m["stale_chunks"] == 3
    assert m["stale_urls"] == sorted([
        "https://doc.dpdk.org/api-1.7/rte__ring_8h.html",
        "https://www.postgresql.org/docs/8.1/runtime-config-wal.html",
        "http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html",
    ])


def test_duplicate_paragraphs_are_normalised_and_short_lines_are_ignored():
    context = ctx(
        chunk("https://man7.org/a", "A", f"{LINE}\nshort\nshort"),
        chunk("https://man7.org/b", "B", f"  {LINE.upper()}  \nA different long line that appears only once in this context, really."),
        chunk("https://man7.org/c", "C", LINE.replace("producer", "consumer")),
    )
    m = analyze(context)
    assert m["duplicate_paragraphs"] == 1
    assert m["duplicate_chars"] > 0
    assert analyze(chunk("https://man7.org/a", "A", f"{LINE}\n{LINE}"))["duplicate_paragraphs"] == 1


def test_max_chunks_per_url_and_first_ten_in_order():
    urls = [f"https://man7.org/{i}" for i in range(12)]
    context = ctx(*[chunk(u, "t") for u in urls[:3]], chunk(urls[0], "t"), chunk(urls[0], "t"), *[chunk(u, "t") for u in urls[3:]])
    m = analyze(context)
    assert m["max_chunks_per_url"] == 3
    assert m["first10"] == urls[:10]


def test_budget_cut_is_a_context_as_long_as_the_budget():
    context = ctx(chunk("https://man7.org/a", "A", "q" * 200))
    assert analyze(context, budget=len(context))["at_budget"] is True
    assert analyze(context, budget=len(context) + 1)["at_budget"] is False
    assert analyze(context[:-50], budget=len(context) - 50)["at_budget"] is True


def test_empty_and_headerless_contexts_do_not_fail():
    for text in ("", "just text without headers"):
        m = analyze(text)
        assert (m["chunks"], m["sources"], m["primary_share"], m["max_chunks_per_url"]) == (0, 0, 0.0, 0)


def _run_dir(tmp_path, name, contexts, profile="systems", source_map=None, topic="T", rtype="research_report"):
    d = tmp_path / name
    d.mkdir()
    (d / "report.md").write_text(f'---\nquery: "{topic}"\nprofile: "{profile}"\nreport_type: "{rtype}"\n---\n\n# r\n', encoding="utf-8")
    content = {"context": contexts, "source_map": source_map or {}}
    (d / "trace.json").write_text(json.dumps({"events": [], "content": content}), encoding="utf-8")
    return d


def test_run_folder_profile_comes_from_the_report_metadata(tmp_path):
    c = ctx(chunk("https://www.st.com/resource/en/reference_manual/rm0090.pdf", "RM0090 Rev 19", "x" * 100))
    hw = cm.analyze_run(_run_dir(tmp_path, "20_aaaaaaaa", [c], profile="hardware"))
    sy = cm.analyze_run(_run_dir(tmp_path, "21_bbbbbbbb", [c], profile="systems"))
    assert hw["meta"]["profile"] == "hardware" and hw["meta"]["run_id"] == "aaaaaaaa"
    assert hw["summary"]["primary_share"] == 1.0 and sy["summary"]["primary_share"] == 0.0
    assert cm.analyze_run(_run_dir(tmp_path, "22_cccccccc", [c], profile="systems"), profile_id="hardware")["summary"]["primary_share"] == 1.0


def test_detailed_run_reports_every_context_and_a_single_context_says_so(tmp_path):
    main = ctx(chunk("https://man7.org/a", "A", "m" * 100))
    sub1 = ctx(chunk("https://man7.org/b", "B", "s" * 100), chunk("https://www.youtube.com/x", "v", "v" * 100))
    run = cm.analyze_run(_run_dir(tmp_path, "23_dddddddd", [main, sub1], rtype="detailed_report"))
    assert run["n_contexts"] == 2 and len(run["contexts"]) == 2
    s = run["summary"]
    assert (s["contexts"], s["chunks"], s["sources"], s["deny_chunks"]) == (2, 3, 3, 1)
    assert run["contexts"][1]["deny_chunks"] == 1
    single = cm.analyze_run(_run_dir(tmp_path, "24_eeeeeeee", [main]))
    assert "no subtopic" in single["subtopic_contexts"]


def test_wave0_context_file_and_pair_comparison(tmp_path):
    urls = [f"https://man7.org/{i}" for i in range(12)]
    f = tmp_path / "okiaxwca.json"
    f.write_text(json.dumps({"run_id": "okiaxwca", "profile": "systems", "report_type": "research_report", "topic": "T",
                             "context": [ctx(*[chunk(u, "t") for u in urls])]}), encoding="utf-8")
    a = cm.analyze_run(f)
    assert a["meta"]["run_id"] == "okiaxwca" and a["summary"]["sources"] == 12
    swapped = urls[:5] + [urls[6], urls[5]] + urls[7:]
    b = cm.analyze_run(_run_dir(tmp_path, "25_ffffffff", [ctx(*[chunk(u, "t") for u in swapped])]))
    cmp = cm.compare_pair(a, b)
    assert (cmp["first10_common"], cmp["same_order_prefix"], cmp["identical"]) == (10, 5, False)
    assert cm.compare_pair(a, a) == {"first10_common": 10, "first10_total": 10, "same_order_prefix": 10, "identical": True}


def test_table_has_a_row_per_run_and_a_mean_per_topic(tmp_path):
    c1 = ctx(chunk("https://man7.org/a", "A", "x" * 100))
    c2 = ctx(chunk("https://man7.org/a", "A", "x" * 100), chunk("https://www.youtube.com/x", "v", "v" * 100))
    runs = [cm.analyze_run(_run_dir(tmp_path, "26_11111111", [c1])), cm.analyze_run(_run_dir(tmp_path, "27_22222222", [c2]))]
    table = cm.markdown_table(runs, by_topic=True)
    lines = table.splitlines()
    assert len(lines) == 2 + 2 + 1  # header, separator, two runs, one mean
    assert "| 11111111 |" in lines[2] and "**mean** (2)" in lines[-1]


def test_problem_lists_name_mailing_list_forum_and_stale_urls_per_topic(tmp_path):
    c = ctx(
        chunk("https://lwn.net/Articles/879724", "Zero-copy", "This is the third RFC posting."),
        chunk("https://stackoverflow.com/questions/1/x", "q"),
        chunk("https://doc.dpdk.org/api-1.7/x.html", "DPDK x"),
        chunk("https://doc.dpdk.org/api/x.html", "DPDK x"),
    )
    out = cm.problem_lists([cm.analyze_run(_run_dir(tmp_path, "30_99999999", [c]))])
    assert "**mailing-list** (1 URL)" in out and "https://lwn.net/Articles/879724" in out
    assert "**forum** (1 URL)" in out and "stackoverflow.com" in out
    assert "**stale** (1 URL)" in out and "api-1.7" in out


def test_numbered_core_format_is_split_into_the_original_chunks_and_matches_the_old_format():
    a, b = "https://man7.org/a", "https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html"
    old = ctx(chunk(a, "A", "one " + "x" * 80), chunk(a, "A", "two " + "y" * 80), chunk(b, "Ring 21.02.0 documentation"))
    new = (f"[1] Source: {a} | Tier: primary | Type: docs\nTitle: A\nContent: one {'x' * 80}\nTitle: A\nContent: two {'y' * 80}\n\n"
           f"[2] Source: {b} | Tier: primary | Type: docs | Version: 21.02\nTitle: Ring 21.02.0 documentation\nContent: filler text of this chunk {b}\n")
    got_old = [(c["url"], c["title"]) for c in cm.parse_chunks(old)]
    got_new = [(c["url"], c["title"]) for c in cm.parse_chunks(new)]
    assert got_old == got_new == [(a, "A"), (a, "A"), (b, "Ring 21.02.0 documentation")]
    m_old, m_new = analyze(old), analyze(new)
    for key in ("chunks", "sources", "primary_share", "max_chunks_per_url", "stale_chunks"):
        assert m_old[key] == m_new[key], key
    assert [c["n"] for c in m_new["chunk_list"]] == [1, 1, 2]


def test_header_of_later_subqueries_with_a_leading_space_is_a_chunk():
    text = chunk("https://man7.org/a", "A") + "\n " + chunk("https://man7.org/b", "B")  # the join of sub-queries puts a space before the header
    assert [c["url"] for c in cm.parse_chunks(text)] == ["https://man7.org/a", "https://man7.org/b"]
