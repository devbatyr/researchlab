"""MP-60 (core 0.3.32): big documents of «Моих документах» - sections, chunks with breadcrumbs, selection by the embeddings, patches 4f/4g/4h.

The pure functions run in the bot test image. The tests that write a PDF need PyMuPDF (the core image has it): they are skipped here.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
for name in ("researchlab_chunking", "researchlab_raw", "researchlab_source_meta", "researchlab_context", "researchlab_pdf"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
rp = sys.modules["researchlab_pdf"]
rc = sys.modules["researchlab_context"]

TOC = [[1, "28 Serial peripheral interface", 1], [2, "28.5 Control registers", 1], [3, "28.5.1 SPI control register 1 (SPI_CR1)", 2],
       [3, "28.5.2 SPI control register 2 (SPI_CR2)", 3]]
PAGES = [
    "28 Serial peripheral interface\nThe SPI interface is a serial bus.",
    "28.5.1 SPI control register 1 (SPI_CR1)\nBit 6 SPE enables the SPI peripheral. BR[2:0] sets the baud rate.",
    "28.5.2 SPI control register 2 (SPI_CR2)\nBit 1 TXEIE enables the TXE interrupt.",
]


class FakeEmbeddings:
    """Vectors by keyword: SPE / CR1 on the first axis, a query about anything else on the third, the other texts on the second."""

    def embed_query(self, q):
        return [1.0, 0.0, 0.0] if ("SPE" in q or "CR1" in q) else [0.0, 0.0, 1.0]

    def embed_documents(self, texts):
        return [[1.0, 0.0, 0.0] if ("SPE" in t or "SPI_CR1" in t) else [0.0, 1.0, 0.0] for t in texts]


def _heading_text():
    return ("RM0090 reference manual\n\n28 Serial peripheral interface\nThe SPI interface is a serial bus.\n\n"
            "28.5 Control registers\nSome text about registers.\n\n"
            "28.5.1 SPI control register 1 (SPI_CR1)\nBit 6 SPE enables the SPI peripheral.\n")


# ---- sections ----------------------------------------------------------------------------------------------------------------------------------------


def test_outline_gives_sections_with_the_chain_of_parents_and_the_page_text():
    secs = rp.sections_from_toc(TOC, PAGES)
    assert [s["no"] for s in secs] == ["28", "28.5", "28.5.1", "28.5.2"] and all(s["method"] == "toc" for s in secs)
    cr1 = next(s for s in secs if "SPI_CR1" in s["parts"][-1])
    assert cr1["parts"] == ["28 Serial peripheral interface", "28.5 Control registers", "28.5.1 SPI control register 1 (SPI_CR1)"]
    assert "SPE enables the SPI peripheral" in cr1["body"] and "TXEIE" not in cr1["body"]


def test_outline_entry_that_shares_its_page_with_the_next_has_no_text_of_its_own():
    secs = rp.sections_from_toc([[1, "28 SPI", 1], [2, "28.5 Control", 1]], PAGES[:1])
    assert secs[0]["body"] == "" and "serial bus" in secs[1]["body"]


def test_headings_without_outline_are_read_by_number_and_title():
    secs = rp.sections_from_headings(_heading_text())
    assert [s["no"] for s in secs] == ["", "28", "28.5", "28.5.1"]
    cr1 = secs[-1]
    assert cr1["parts"] == ["28 Serial peripheral interface", "28.5 Control registers", "28.5.1 SPI control register 1 (SPI_CR1)"]
    assert "SPE enables" in cr1["body"]
    assert rp.sections_from_headings("no heading here at all, just words.") == []


def test_markdown_sections_follow_the_hash_headings():
    text = "# Title\nintro\n## Part A\nalpha\n### Sub\nbeta\n## Part B\ngamma\n"
    method, secs = rp.sections_of_file("doc.md", text)
    assert method == "markdown" and [s["parts"][-1] for s in secs] == ["Title", "Part A", "Sub", "Part B"]
    assert secs[2]["parts"] == ["Title", "Part A", "Sub"]


def test_text_without_headings_is_one_flat_section():
    method, secs = rp.sections_of_file("notes.txt", "plain words only")
    assert method == "flat" and len(secs) == 1 and secs[0]["body"] == "plain words only"


# ---- chunks and breadcrumbs --------------------------------------------------------------------------------------------------------------------------


def test_every_chunk_starts_with_source_and_the_breadcrumb_and_is_at_most_1000_characters():
    secs = rp.sections_from_headings(_heading_text() + ("Bit text. " * 400))  # one long section
    chunks = rp.chunks_of("RM0090", secs)
    assert chunks and all(len(c["text"].split("\n", 2)[2]) <= 1000 for c in chunks)
    assert all(c["text"].startswith("Source: RM0090") and "| Tier: primary | Type: document\nSection: RM0090" in c["text"] for c in chunks)
    assert all(c["text"].startswith("Source: RM0090 § ") for c in chunks if c["section"] != "RM0090")  # a numbered section is a source of its own
    assert any(c["text"].split("\n")[1] == "Section: RM0090 > 28 Serial peripheral interface" for c in chunks)
    cr1 = [c for c in chunks if "SPI_CR1" in c["section"]]
    assert cr1 and cr1[0]["section"] == "RM0090 > 28 Serial peripheral interface > 28.5 Control registers > 28.5.1 SPI control register 1 (SPI_CR1)"


def test_chunk_ids_are_file_section_and_number_and_stay_unique_when_a_number_repeats():
    text = "28.5 Registers\nfirst body\n\n28.5 Registers\nsecond body\n"
    chunks = rp.chunks_of("RM0090", rp.sections_from_headings(text))
    ids = [c["id"] for c in chunks]
    assert len(ids) == len(set(ids)) == 2 and ids[0] == "RM0090#28.5#1"
    assert ids[1].startswith("RM0090#28.5@")


def test_tables_are_not_torn():
    body = "\n".join(f"| reg{i} | 0x{i:02X} |" for i in range(80))
    chunks = rp.chunks_of("RM0090", [rp._section("28", ["28 SPI"], body, "headings")])
    assert len(chunks) > 1
    for c in chunks:
        rows = [line for line in c["text"].split("\n")[2:] if line]
        assert all(line.startswith("| reg") for line in rows)


# ---- selection -----------------------------------------------------------------------------------------------------------------------------------------


def test_selection_by_embedding_threshold_and_whole_chunks_in_the_budget():
    chunks = rp.chunks_of("RM0090", rp.sections_from_headings(_heading_text()))
    emb = FakeEmbeddings()
    vecs = emb.embed_documents([c["text"] for c in chunks])
    kept, best = rp.select(chunks, [emb.embed_query("SPE bit")], vecs, 0.5, 10_000)
    assert kept and all("SPE" in c["text"] or "SPI_CR1" in c["text"] for c in kept)
    assert [best[c["id"]] for c in kept] == sorted((best[c["id"]] for c in kept), reverse=True)  # best first (B5-3)
    tiny, _ = rp.select(chunks, [emb.embed_query("SPE bit")], vecs, 0.5, 1)  # the best chunk does not fit: it is kept as the only one
    assert len(tiny) == 1


def test_a_chunk_below_the_threshold_is_not_taken():
    chunks = rp.chunks_of("RM0090", rp.sections_from_headings(_heading_text()))
    kept, _ = rp.select(chunks, [[0.0, 1.0]], [[1.0, 0.0] for _ in chunks], 0.5, 10_000)
    assert kept == []


def test_local_context_with_mock_embeddings_takes_the_section_and_puts_breadcrumbs_first():
    docs = [{"raw_content": _heading_text(), "url": "RM0090.md", "path": None}]
    text, stats = asyncio.run(rp.local_context(docs, ["SPE bit"], FakeEmbeddings(), 100_000, limit=0.5))
    assert "Section: RM0090 > 28 Serial peripheral interface > 28.5 Control registers > 28.5.1 SPI control register 1 (SPI_CR1)" in text
    assert stats["selected"] >= 1 and stats["empty_selection"] == 0 and stats["method"] == "headings" and stats["chunks"] >= 2
    assert stats["per_file"] == [{"file": "RM0090", "method": "headings", "sections": 4, "chunks": stats["chunks"]}]


def test_an_empty_selection_is_an_empty_context_and_never_the_start_of_the_document():
    docs = [{"raw_content": _heading_text(), "url": "RM0090.md", "path": None}]
    text, stats = asyncio.run(rp.local_context(docs, ["unrelated ocean tides"], FakeEmbeddings(), 100_000, limit=0.5))
    assert text == "" and stats["empty_selection"] == 1 and stats["selected"] == 0 and stats["chunks"] > 0
    assert "reference manual" not in text  # the old fallback sent the first lines of the document


def test_no_chunks_is_no_context_and_not_an_empty_selection():
    text, stats = asyncio.run(rp.local_context([{"raw_content": "", "url": "e.txt", "path": None}], ["q"], FakeEmbeddings(), 1000))
    assert text == "" and stats["chunks"] == 0 and stats["empty_selection"] == 0


def test_group_documents_joins_the_pages_of_one_file_in_order():
    docs = [{"raw_content": "p1", "url": "a.pdf", "path": "/x/a.pdf"}, {"raw_content": "p2", "url": "a.pdf", "path": "/x/a.pdf"},
            {"raw_content": "b", "url": "b.md", "path": None}]
    files = rp.group_documents(docs)
    assert [f["file"] for f in files] == ["a", "b"] and files[0]["text"] == "p1\np2"


def test_threshold_default_and_env(monkeypatch):
    monkeypatch.delenv("SIMILARITY_THRESHOLD", raising=False)
    assert rp.threshold() == 0.35
    monkeypatch.setenv("SIMILARITY_THRESHOLD", "0.5")
    assert rp.threshold() == 0.5
    monkeypatch.setenv("SIMILARITY_THRESHOLD", "bogus")
    assert rp.threshold() == 0.35


# ---- PDF (PyMuPDF; the core image has it) --------------------------------------------------------------------------------------------------------------


def _write_pdf(path: Path, with_toc: bool):
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    for text in PAGES:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=10)
    if with_toc:
        doc.set_toc(TOC)
    doc.save(str(path))
    doc.close()
    return path


def test_pdf_outline_is_read_by_pymupdf(tmp_path):
    pytest.importorskip("fitz")
    pdf = _write_pdf(tmp_path / "RM0090.pdf", with_toc=True)
    toc, pages = rp.read_pdf(str(pdf))
    assert [t[1] for t in toc][:2] == ["28 Serial peripheral interface", "28.5 Control registers"] and len(pages) == 3
    method, secs = rp.sections_of_file(str(pdf), "")
    assert method == "toc" and any(s["parts"][-1].startswith("28.5.1") for s in secs)


def test_pdf_without_outline_falls_back_to_headings(tmp_path):
    pytest.importorskip("fitz")
    pdf = _write_pdf(tmp_path / "RM0090.pdf", with_toc=False)
    method, secs = rp.sections_of_file(str(pdf), "")
    assert method == "headings" and any("SPI_CR1" in s["parts"][-1] for s in secs)


def test_local_context_on_a_pdf_takes_the_register_section_with_its_breadcrumb(tmp_path):
    pytest.importorskip("fitz")
    pdf = _write_pdf(tmp_path / "RM0090.pdf", with_toc=True)
    docs = [{"raw_content": PAGES[0], "url": "RM0090.pdf", "path": str(pdf)}, {"raw_content": PAGES[1], "url": "RM0090.pdf", "path": str(pdf)}]
    text, stats = asyncio.run(rp.local_context(docs, ["SPE bit"], FakeEmbeddings(), 100_000, limit=0.5))
    assert "RM0090 > 28 Serial peripheral interface > 28.5 Control registers > 28.5.1 SPI control register 1 (SPI_CR1)" in text
    assert stats["per_file"][0]["method"] == "toc" and stats["selected_ids"]


# ---- patches 4f / 4g / 4h ----------------------------------------------------------------------------------------------------------------------------


def _patch_src():
    return (ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8")


def test_patch_4f_takes_the_big_documents_from_the_module_and_keeps_the_small_ones_whole():
    src = _patch_src()
    start = src.index("res_new_local_method = '''")
    end = src.index('apply(researcher_path, "patch_4f_p32_local_method"', start)
    new = src[start:end]
    assert "from ..researchlab_pdf import local_context as _local_context" in new
    assert "final_chunks" not in new and "selected_chunk_indices" not in new  # the old cut and the start-of-document fallback are gone
    assert 'return "\\\\n\\\\n".join(docs_formatted)' in new  # case 1 (the whole document) is unchanged
    assert "local_docs" in new and "memory.get_embeddings()" in new


def test_patch_4g_keeps_the_path_of_a_page_for_the_pdf_sections():
    src = _patch_src()
    start = src.index("doc_old_path = ")
    end = src.index('apply(doc_path, "patch_4g_document_loader_path"', start)
    block = src[start:end]
    assert '"path": page.metadata' in block and block.count('"path"') == 1


def test_patch_4h_installs_the_module_next_to_the_facts_module():
    src = _patch_src()
    assert 'install_file(f"{CORE_EXT_DIR}/researchlab_pdf.py", f"{pkg_dir}/researchlab_pdf.py", "patch_4h_local_pdf_module")' in src


def test_the_per_source_limit_of_the_writer_context_does_not_cut_a_local_document_but_still_cuts_a_web_page():
    local = "".join(f"Source: RM0090\nSection: RM0090 > {i}\nText of chunk {i} with enough words to pass the minimum paragraph length.\n\n" for i in range(6))
    out = rc.build_context(local, {"primary_domains": [], "secondary_domains": [], "deny_domains": []}, {}, 100_000, 4, "q", "research_report")
    assert out["stats"]["dropped"]["per_source_limit"] == 0 and out["text"].count("Text of chunk") == 6
    web = "".join(f"Source: https://www.st.com/rm0090\nTitle: T\nContent: chunk {i} with enough words to pass the minimum paragraph length.\n\n" for i in range(6))
    out_web = rc.build_context(web, {"primary_domains": ["st.com"], "secondary_domains": [], "deny_domains": []}, {}, 100_000, 4, "q", "research_report")
    assert out_web["stats"]["dropped"]["per_source_limit"] == 2
