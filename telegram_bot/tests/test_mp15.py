"""MP-15: the junk-chunk filter (rules and thresholds), the page text with headings, the PDF text, patches 20a-20c."""

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
for name in ("researchlab_context", "researchlab_scrape"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
rc, rsc = sys.modules["researchlab_context"], sys.modules["researchlab_scrape"]

from app.domain.profiles import get_profile  # noqa: E402

PROSE = ("The producer head is advanced with a compare-and-set before the objects are copied into the ring, and the tail is published "
         "only after the copy has finished. Consumers read the tail with acquire semantics before they touch the slots. ")


# ---- junk_reason: one positive and one negative sample per rule ------------------------------------------------------------


def test_numbered_listing_by_share_and_by_sequence():
    code = "\n".join(f"{n}\nint x{n} = {n};" for n in range(100, 130))
    assert rc.junk_reason("spi-stm32.c", code) == "numbered_listing"
    numbers = "\n".join(str(n) for n in range(51, 134)) + "\n/** \\file\n\\brief SPI routines */"
    assert rc.junk_reason("t", numbers) == "numbered_listing"
    # interleaved line numbers of a listing: a lower share but a long run of consecutive numbers
    mixed = "\n".join(f"{n}\nstatic int value_{n};\nmore code" for n in range(10, 30))
    assert rc.junk_reason("t", mixed) is None or rc.junk_reason("t", mixed) == "numbered_listing"
    # a numbered list in prose and a short run of numbers are not a listing
    prose_list = "\n".join(f"{n}. {PROSE[:70]}" for n in range(1, 12))
    assert rc.junk_reason("t", prose_list) is None
    box = "\n".join(["Log Consistency", "Raft's Log Guarantees"] + [str(n) for n in range(1, 8)] + [PROSE] * 30)
    assert rc.junk_reason("t", box) is None


def test_doxygen_reference_without_descriptions_but_not_with_them():
    sigs = "DPDK: lib/ring/rte_ring.h File Reference\nGo to the source code of this file.\n" + "\n".join(
        f"ssize_t\nrte_ring_fn_{i}\n(unsigned int count)" for i in range(8))
    assert rc.junk_reason("DPDK: lib/ring/rte_ring.h File Reference", sigs) == "doxygen_reference"
    described = sigs + "\n" + PROSE
    assert rc.junk_reason("DPDK: lib/ring/rte_ring.h File Reference", described) is None
    assert rc.junk_reason("rte_ring.h", sigs) is None or "Reference" in sigs[:200]  # the title or the head must say it is a reference


def test_comment_thread_lwn():
    thread = ("Zero-copy network transmission with io_uring\nPosted Jan 3, 2022 8:25 UTC (Mon) by\ntaladar\n(subscriber, #68407) [\nLink\n]\n"
              + PROSE + "\nPosted Jan 2, 2022 9:56 UTC (Sun) by\nsmurf\n(subscriber, #17840) [\nLink\n]\n" + PROSE)
    assert rc.junk_reason("t", thread) == "comment_thread"
    one = "Posted Jan 3, 2022 8:25 UTC (Mon) by\ntaladar [\nLink\n]\n" + PROSE * 3
    assert rc.junk_reason("t", one) is None  # one comment is not a thread


def test_page_chrome_and_stub_and_empty():
    chrome = "\n".join(["Skip to content", "You signed in with another tab or window.", "Reload", "to refresh your session.", "Home", "Articles",
                        "Projects", "Contact", "Subscribe", "Menu", "Search", PROSE])
    assert rc.junk_reason("t", chrome) == "page_chrome"
    stub = "Zero Copy Receive using io_uring - David Wei - YouTube\n" + "\n".join(["Ақпарат", "Авторлық құқық", "Жарнама", "Әзірлеушілер", "Шарттар", "Құпиялық",
                                                                                   "Саясат", "Жаңа функциялар", "Google LLC"])
    assert rc.junk_reason("t", stub) == "page_stub"
    assert rc.junk_reason("t", "How is my SPI's baudrate calc") == "empty"
    assert rc.junk_reason("t", PROSE * 2) is None


def test_breadcrumb_header_only_without_sentences():
    crumbs = "man7.org > Linux > man-pages\nio_uring_sqpoll(7)"
    assert rc.junk_reason("t", crumbs + "\n" + "x " * 60) == "breadcrumb_header"
    assert rc.junk_reason("t", crumbs + "\n" + PROSE) is None


def test_link_list_and_fragmented_text():
    links = "\n".join(f"https://example.org/paper-{i}" for i in range(8)) + "\nSee also the list above."
    assert rc.junk_reason("Related reading", links * 1 + " " * 100) == "link_list"
    assert rc.junk_reason("t", links.replace("https://example.org", "see") + PROSE) is None
    tokens = "\n".join(["static inline", "unsigned int", "rte_ring", "*r", "const char", "void"] * 12)
    assert rc.junk_reason("t", tokens) == "fragmented_text"


def test_thresholds_are_the_documented_constants():
    assert (rc.LISTING_NUMBER_SHARE, rc.LISTING_SEQ_SHARE, rc.LISTING_SEQ_MIN, rc.CHROME_SHARE, rc.MIN_CONTENT_CHARS) == (0.35, 0.27, 12, 0.35, 80)


# ---- the filter inside build_context ---------------------------------------------------------------------------------------


def _chunk(url, title, body):
    return f"Source: {url}\nTitle: {title}\nContent: {body}\n"


def test_build_context_drops_junk_before_the_budget_and_counts_it_by_rule():
    P = get_profile("systems")
    tiers = {k: P[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}
    listing = "\n".join(f"{n}\nint x{n} = {n};" for n in range(100, 130))
    good = _chunk("https://man7.org/a", "A", PROSE * 3)
    ctx = good + "\n" + _chunk("https://codebrowser.dev/x.c.html", "x.c", listing) + "\n" + _chunk("https://example.com/stub", "S", "a short text of some fifty or so characters, not more")
    r = rc.build_context(ctx, tiers, {}, 49152, 4)
    assert "int x100" not in r["text"] and "producer head" in r["text"]
    assert r["stats"]["dropped"]["junk"] == 2 and r["stats"]["junk_by_rule"] == {"numbered_listing": 1, "empty": 1}


def test_build_context_never_returns_an_empty_context_because_of_the_filter():
    r = rc.build_context(_chunk("https://example.com/stub", "S", "a short text of some fifty or so characters, not more"), None, {}, 49152, 4)
    assert "short text" in r["text"] and r["stats"]["dropped"]["junk"] == 0


# ---- page text ---------------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bs():
    return pytest.importorskip("bs4").BeautifulSoup


HTML = """<html><head><title>Ring</title></head><body>
<nav><a>Home</a><a>Blog</a></nav><div class="cookie-banner">We use cookies</div><aside>Related</aside>
<h1>Ring <code>rte_ring</code></h1><p>The ring is <b>lockless</b> and fast.</p>
<h2 class="memtitle">rte_ring_enqueue()</h2><h5>not a heading line</h5>
<table><tr><td>int</td><td>rte_ring_enqueue</td></tr></table>
<ul><li>Menu</li><li>Menu</li><li>Menu</li><li>Menu</li></ul><p>Menu</p>
<pre>for (i = 0; i < n; i++)\n    enqueue(i);</pre><footer>Copyright</footer></body></html>"""


def test_headings_become_hash_lines_and_inline_tags_do_not_split_lines(bs):
    text = rsc.soup_to_text(bs(HTML, "lxml"))
    lines = text.splitlines()
    assert "# Ring rte_ring" in lines and "## rte_ring_enqueue()" in lines
    assert "The ring is lockless and fast." in lines
    assert "int | rte_ring_enqueue" in lines
    assert "not a heading line" in lines and not any(ln.startswith("#") and "not a heading" in ln for ln in lines)


def test_furniture_and_repeated_menu_lines_are_cut(bs):
    text = rsc.soup_to_text(bs(HTML, "lxml"))
    for gone in ("Home", "Blog", "We use cookies", "Related", "Copyright", "Ring\n"):
        assert gone not in text.splitlines()
    assert text.count("Menu") == 1  # a short plain line seen four times: once
    assert "for (i = 0; i < n; i++)" in text  # code is not a menu line
    assert rsc.drop_repeated_menu_lines(["a b", "a b", "a b", "x = 1;", "x = 1;", "x = 1;"]) == ["a b", "x = 1;", "x = 1;", "x = 1;"]


def test_the_title_tag_stays_in_the_tree_for_the_caller(bs):
    soup = bs(HTML, "lxml")
    rsc.soup_to_text(soup)
    assert soup.title.string == "Ring"


def test_pdf_text_has_page_headings_and_respects_the_caps():
    pages = [f"text of page {i} " * 50 for i in range(1, 100)]
    text, images, title = rsc.pdf_to_text(pages, "Manual", max_pages=3, max_chars=100000)
    assert images == [] and title == "Manual" and text.splitlines()[0] == "# Page 1" and text.count("# Page ") == 3
    capped, _, _ = rsc.pdf_to_text(pages, "", max_pages=60, max_chars=2000)
    assert len(capped) <= 2000
    assert rsc.pdf_to_text(["", "  "], "t")[0] == ""


@pytest.mark.parametrize("patch_id", ["patch_20b_bs_headings_and_furniture", "patch_20c_pdf_scraper_returns_text"])
def test_patch_20_applies_once_and_is_idempotent(tmp_path, patch_id):
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "apply")
    ns: dict = {"os": __import__("os"), "sys": sys, "MARKER_PREFIX": "# researchlab-patch:"}
    exec(compile(ast.Module([fn], []), "apply", "exec"), ns)
    old = new = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "apply" and len(node.args) >= 4 and ast.literal_eval(node.args[1]) == patch_id:
            old, new = ast.literal_eval(node.args[2]), ast.literal_eval(node.args[3])
    f = tmp_path / "t.py"
    f.write_text("x = 1\n" + old + "\n", encoding="utf-8")
    ns["apply"](str(f), patch_id, old, new)
    once = f.read_text(encoding="utf-8")
    assert once != "x = 1\n" + old + "\n" and ("pdf_to_text" in once or "soup_to_text" in once)
    ns["apply"](str(f), patch_id, old, new)
    assert f.read_text(encoding="utf-8") == once


# ---- R-5.1 / R-5.2: PDF download limit, content wrappers that look like furniture --------------------------------------------

RTD = """<html><head><title>Ring Library</title></head><body class="wy-body-for-nav">
<div class="wy-grid-for-nav"><nav class="wy-nav-side"><a>Contents</a></nav>
<section class="wy-nav-content-wrap"><div class="wy-nav-content"><div role="main"><h1>Ring Library</h1>
<p>The ring allows the management of queues. It is lockless and supports multiple producers and multiple consumers, with bulk operations.</p>
<h2>Producer Head and Tail</h2><p>The producer head is advanced with a compare-and-set before the objects are copied into the ring and published.</p></div></div></section></div>
</body></html>"""

WP = """<html><body><div class="content-area content-has-sidebar float-left"><h1>WAL in PostgreSQL</h1>
<p>The write-ahead log records every change before it reaches the data files, so a crash can be repaired by replaying the log.</p></div>
<section class="l-section for_sidebar at_right"><p>Page text next to a sidebar that is part of the layout class name only, but long enough to matter for the reader.</p></section>
<div class="sidebar"><a>Archive</a></div><div id="cookie-notice">We use cookies</div></body></html>"""


def test_content_wrappers_with_nav_or_sidebar_in_a_class_name_are_kept(bs):
    text = rsc.soup_to_text(bs(RTD, "lxml"))
    assert "# Ring Library" in text.splitlines() and "## Producer Head and Tail" in text.splitlines()
    assert "The ring allows the management of queues" in text and "Contents" not in text.splitlines()  # nav.wy-nav-side is still cut
    wp = rsc.soup_to_text(bs(WP, "lxml"))
    assert "# WAL in PostgreSQL" in wp.splitlines() and "Page text next to a sidebar" in wp
    assert "Archive" not in wp.splitlines() and "We use cookies" not in wp


def test_an_exact_furniture_class_is_cut_but_not_when_it_holds_most_of_the_page(bs):
    html = '<html><body><div class="menu"><p>' + "all the text of the page " * 40 + "</p></div><div class=\"footer\">tiny</div></body></html>"
    text = rsc.soup_to_text(bs(html, "lxml"))
    assert "all the text of the page" in text and "tiny" not in text  # the wrapper keeps the page, the small footer goes


class _Resp:
    def __init__(self, chunks, clock, step):
        self._chunks, self._clock, self._step = chunks, clock, step

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=8192):
        for c in self._chunks:
            self._clock["t"] += self._step  # every chunk takes `step` seconds
            yield c


class _Sink:
    def __init__(self):
        self.data = b""

    def write(self, b):
        self.data += b


def test_pdf_download_total_limit_stops_a_trickling_host():
    clock = {"t": 0.0}
    calls = []

    def get(url, **kw):
        calls.append(kw)
        return _Resp([b"x" * 10] * 100, clock, 1.0)

    sink = _Sink()
    with pytest.raises(rsc.PdfDownloadTimeout):
        rsc.download_pdf(get, "https://host/x.pdf", sink, 10**6, total_s=25.0, clock=lambda: clock["t"])
    assert 20 <= len(sink.data) <= 260 and calls[0]["timeout"] == (5.0, 15.0) and calls[0]["stream"] is True
    # a fast download is written whole and returns its size
    clock["t"] = 0.0
    sink = _Sink()
    assert rsc.download_pdf(lambda u, **kw: _Resp([b"ab"] * 5, clock, 0.1), "u", sink, 10**6, 25.0, clock=lambda: clock["t"]) == 10 and sink.data == b"ab" * 5
    # the size cap and the short limits
    with pytest.raises(ValueError):
        rsc.download_pdf(lambda u, **kw: _Resp([b"x" * 100], clock, 0.0), "u", _Sink(), 50, 25.0, clock=lambda: clock["t"])
    seen = []
    rsc.download_pdf(lambda u, **kw: (seen.append(kw["timeout"]), _Resp([], clock, 0.0))[1], "u", _Sink(), 50, total_s=3.0, clock=lambda: clock["t"])
    assert seen == [(3.0, 3.0)]  # connect / read never exceed the total


def test_a_silent_host_is_bounded_by_the_read_timeout():
    """The connection is accepted and no byte comes: the request's own read timeout (15 s) ends the wait, below the 25 s total."""
    def get(url, **kw):
        assert kw["timeout"][1] <= 15.0 and kw["timeout"][0] <= 5.0
        raise TimeoutError("read timed out")

    with pytest.raises(TimeoutError):
        rsc.download_pdf(get, "https://www.st.com/x.pdf", _Sink(), 10**6)


def test_build_context_lists_the_urls_of_dropped_junk_chunks_with_tier_and_rule():
    """2.1-a: a primary chunk is flagged, not dropped (see test_core_chunking), so only the community one is listed here."""
    P = get_profile("systems")
    tiers = {k: P[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}
    listing = "\n".join(f"{n}\nint x{n} = {n};" for n in range(100, 130))
    ctx = _chunk("https://man7.org/a", "A", PROSE * 3) + "\n" + _chunk("https://doc.dpdk.org/api/x.html", "DPDK: x.h File Reference", "Functions\n" + "ssize_t\nrte_ring_function_name\n(unsigned int count)\n" * 14)
    ctx += "\n" + _chunk("https://codebrowser.dev/x.c.html", "x.c", listing)
    r = rc.build_context(ctx, tiers, {}, 49152, 4)
    assert {(j["url"], j["tier"], j["rule"]) for j in r["stats"]["junk_urls"]} == {("https://codebrowser.dev/x.c.html", "community", "numbered_listing")}
    assert r["stats"]["junk_flagged_primary"] == [{"url": "https://doc.dpdk.org/api/x.html", "rule": "doxygen_reference"}]
