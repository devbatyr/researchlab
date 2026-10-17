"""Wave 5 (core 0.3.34): the замечания MP-60 (B5-2 fact check on a local context, B5-3 best chunks first, B5-4 a source per section) and MP-61
(report_source=hybrid: the documents first with their budget share; patch 4i and the budget parameter of patch 4f).

The local-document code needs the core's modules (researchlab_pdf, researchlab_facts, researchlab_context); they are loaded from
scripts/core_ext here, the same way the other core tests load them.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
for name in ("researchlab_chunking", "researchlab_raw", "researchlab_source_meta", "researchlab_context", "researchlab_facts", "researchlab_pdf"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
rp, rc, rf = sys.modules["researchlab_pdf"], sys.modules["researchlab_context"], sys.modules["researchlab_facts"]

HEADING = ("RM0090 reference manual\n\n28 Serial peripheral interface\nThe SPI interface is a serial bus.\n\n"
           "28.5 Control registers\nSome text about registers.\n\n"
           "28.5.1 SPI control register 1 (SPI_CR1)\nBit 6 SPE enables the SPI peripheral and is set by software.\n")
FILLER = "Filler chapter about timers and clocks, with plenty of words in it. " * 6
NO_TIERS = {"primary_domains": [], "secondary_domains": [], "deny_domains": []}
SECTION = " § 28.5.1 SPI control register 1 (SPI_CR1)"


class FakeEmbeddings:
    """SPE / CR1 on the first axis, a query about anything else on the third; the other texts on the second."""

    def embed_query(self, q):
        return [1.0, 0.0, 0.0] if ("SPE" in q or "CR1" in q) else [0.0, 0.0, 1.0]

    def embed_documents(self, texts):
        return [[1.0, 0.0, 0.0] if ("SPE" in t or "SPI_CR1" in t) else [0.0, 1.0, 0.0] for t in texts]


def _local(docs, query="SPE bit", limit=0.5):
    return asyncio.run(rp.local_context(docs, [query], FakeEmbeddings(), 100_000, limit=limit))


def _numbered(text):
    return rc.build_context(text, NO_TIERS, {}, 100_000, 4, "q", "research_report")["text"]


# ---- B5-3: best chunks first -------------------------------------------------------------------------------------------------------------------------


def test_the_best_chunk_leads_the_local_context_and_the_similarities_do_not_increase():
    docs = [{"raw_content": FILLER, "url": "RM0090.md", "path": None}, {"raw_content": HEADING, "url": "RM0090.md", "path": None}]
    text, stats = _local(docs)
    assert text.split("\n")[1] == "Section: RM0090 > 28 Serial peripheral interface > 28.5 Control registers > 28.5.1 SPI control register 1 (SPI_CR1)"
    assert stats["selected_best"] == sorted(stats["selected_best"], reverse=True)


# ---- B5-4: a source per section ------------------------------------------------------------------------------------------------------------------------


def test_each_section_is_numbered_with_tier_primary_and_type_document():
    text, _ = _local([{"raw_content": HEADING, "url": "RM0090.md", "path": None}])
    heads = [line for line in _numbered(text).split("\n") if line.startswith("[")]
    assert heads and all(" | Tier: primary | Type: document" in h for h in heads)
    assert any(h.endswith(SECTION + " | Tier: primary | Type: document") for h in heads)
    assert len(heads) == len(set(heads))


# ---- B5-2: the fact check on a local context ------------------------------------------------------------------------------------------------------------


def test_facts_cited_by_name_or_by_number_on_a_local_context_are_kept_and_the_quote_is_checked_against_the_section():
    numbered = _numbered(_local([{"raw_content": HEADING, "url": "RM0090.md", "path": None}])[0])
    names = rf.source_names(numbered)
    name = next(k for k in names if k.endswith(SECTION.lower()))
    num = names[name]
    quote = "SPE enables the SPI peripheral and is set by software"
    raw = [
        {"aspect": "CR1/CR2 registers", "claim": "SPE", "value": "", "unit": "", "source": name, "quote": quote},
        {"aspect": "CR1/CR2 registers", "claim": "SPE", "value": "", "unit": "", "source": f"[{num}]", "quote": quote},
        {"aspect": "CR1/CR2 registers", "claim": "SPE", "value": "", "unit": "", "source": str(num), "quote": quote},
    ]
    kept, dropped = rf.verify_facts(raw, rf.numbered_sources(numbered), 10, names)
    assert len(kept) == 3 and dropped == {} and all(f["source"] == num for f in kept)
    wrong_quote = [{**raw[2], "quote": "a sentence that is not in the section"}]
    assert rf.verify_facts(wrong_quote, rf.numbered_sources(numbered), 10, names) == ([], {"no_quote_match": 1})
    unknown = [{**raw[0], "source": "RM0090 § 99 nothing"}]
    assert rf.verify_facts(unknown, rf.numbered_sources(numbered), 10, names) == ([], {"no_source": 1})


def test_a_name_that_starts_with_digits_is_read_as_a_name_and_not_as_a_number():
    names = {"28 spi notes.pdf": 7}
    assert rf._source_number("28 spi notes.pdf", names) == 7
    assert rf._source_number("3", names) == 3 and rf._source_number("[4]", names) == 4 and rf._source_number("9 unknown", names) == 9


# ---- MP-61: the hybrid budget ------------------------------------------------------------------------------------------------------------------------------


def test_the_documents_take_their_share_first_and_the_share_is_configurable(monkeypatch):
    monkeypatch.delenv("LOCAL_DOCS_BUDGET_SHARE", raising=False)
    assert rp.docs_budget(49152) == int(49152 * 0.6)
    monkeypatch.setenv("LOCAL_DOCS_BUDGET_SHARE", "0.25")
    assert rp.docs_budget(1000) == 250
    monkeypatch.setenv("LOCAL_DOCS_BUDGET_SHARE", "9")
    assert rp.docs_budget(1000) == 1000
    monkeypatch.setenv("LOCAL_DOCS_BUDGET_SHARE", "x")
    assert rp.docs_budget(1000) == 600


def test_in_a_hybrid_context_the_document_comes_first_and_the_web_after_it():
    web = "Source: https://www.st.com/rm0090\nTitle: T\nContent: web text about the SPI register bits, long enough to be a paragraph.\n\n"
    text, _ = _local([{"raw_content": HEADING, "url": "RM0090.md", "path": None}])
    out = rc.build_context(text + "\n\n" + web, {"primary_domains": ["st.com"], "secondary_domains": [], "deny_domains": []}, {}, 100_000, 4,
                           "q", "research_report")["text"]
    heads = [line for line in out.split("\n") if line.startswith("[")]
    assert heads[0].startswith("[1] Source: RM0090 § ") and heads[-1].startswith("[") and "st.com" in heads[-1]


# ---- patches 4f / 4i ----------------------------------------------------------------------------------------------------------------------------------------


def _patch_src():
    return (ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8")


def test_patch_4i_is_the_hybrid_branch_with_the_documents_first_and_no_documents_means_the_web_only():
    src = _patch_src()
    start = src.index("res_new_hybrid = ")
    block = src[start:src.index('apply(researcher_path, "patch_4i_hybrid_branch"', start)]
    assert "_get_context_from_local_documents(document_data, _docs_budget(_total)) if document_data else" in block
    assert "document_data = []" in block


def test_patch_4f_takes_the_budget_as_a_parameter():
    src = _patch_src()
    start = src.index("res_new_local_method = '''")
    block = src[start:src.index('apply(researcher_path, "patch_4f_p32_local_method"', start)]
    assert "budget_chars: int | None = None" in block and "budget_chars or int(" in block


# ---- MP-62: the files of a run ----------------------------------------------------------------------------------------------------------------------------


def test_the_loader_reads_the_files_of_the_run_and_the_whole_folder_without_a_list():
    assert rp.doc_source({"document_files": ["library/st/RM0090.pdf", "notes.md"]}, "./my-docs") == [
        "./my-docs/library/st/RM0090.pdf", "./my-docs/notes.md"]
    assert rp.doc_source({}, "./my-docs") == "./my-docs"
    assert rp.doc_source(None, "./my-docs") == "./my-docs"


def test_patches_4e_and_4i_read_the_list_of_the_run():
    src = _patch_src()
    e_start = src.index("res_new_local_call = ")
    e_block = src[e_start:src.index('apply(researcher_path, "patch_4e_p32_local_call"', e_start)]
    assert "DocumentLoader(_doc_source(self.researcher.headers, self.researcher.cfg.doc_path))" in e_block
    i_start = src.index("res_new_hybrid = ")
    i_block = src[i_start:src.index('apply(researcher_path, "patch_4i_hybrid_branch"', i_start)]
    assert "DocumentLoader(_doc_source(self.researcher.headers, self.researcher.cfg.doc_path))" in i_block
