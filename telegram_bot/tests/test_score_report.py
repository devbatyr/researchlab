"""scripts/score_report.py (MP-02): parsing, scoring and the real golden files in evals/golden/.

scripts/, helm/ and evals/ are mounted by `make test` / scripts/test.sh at /scripts, /helm, /evals
(next to telegram_bot/ on a host checkout).
"""

import importlib.util
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("score_report", ROOT / "scripts" / "score_report.py")
assert _spec and _spec.loader
sr = importlib.util.module_from_spec(_spec)
sys.modules["score_report"] = sr
_spec.loader.exec_module(sr)

GOLDEN = ROOT / "evals" / "golden"

REPORT = """---
query: "Raft consensus"
profile: "systems"
---

> ⚠️ **Fact check:** 1 values not found in the collected sources: `IORING_OP_CMD` (marked in text).

# Title

## 1. Overview
Intro with `nextIndex` ⚠️[not found in sources] and 5 ms latency [1].

## 2. Details
### 2.1 Sub
Text about Kafka. More about Kafka.

## References
- IORING_OP_CMD in a source title

## 3. After references
Still body text.
"""


def test_clean_body_drops_frontmatter_banner_markers_and_sources_section():
    fm, body = sr.clean_body(REPORT)
    assert fm["query"] == "Raft consensus"
    assert "Fact check" not in body and "IORING_OP_CMD" not in body
    assert "⚠️" not in body and "nextIndex" in body
    assert "## 1. Overview" in body and "Still body text." in body  # content after the sources section stays


def test_sources_variants_are_removed_with_their_subsections():
    md = "# T\n\n## Body\nkeep\n\n## 8. Sources (collected automatically)\n### sub\nx\n\n## Next\nafter\n"
    _, body = sr.clean_body(md)
    assert "keep" in body and "after" in body and "sub" not in body


def test_parse_sections_levels_text_and_code_fences():
    body = "pre\n# A\ntext a\n```\n# not a heading\n```\n## B\ntext b\n"
    secs = sr.parse_sections(body)
    assert [(s["level"], s["title"]) for s in secs] == [(1, "A"), (2, "B")]
    assert "# not a heading" in secs[0]["text"] and "pre" not in secs[0]["text"]


def test_term_regex_uses_identifier_boundaries_and_any_of():
    assert not sr.term_regex("CAS").search("in some cases it fails")
    assert sr.term_regex("CAS").search("uses CAS on the tail")
    assert sr.term_regex("RTS|HTS").search("the hts mode")
    assert sr.term_regex("--wal-segsize").search("initdb --wal-segsize=64")
    assert not sr.term_regex("BR").search("BRANCH")


def test_must_mention_percent_and_missing():
    res = sr.score_must_mention("RequestVote and AppendEntries", ["RequestVote", "AppendEntries", "currentTerm", "x|y"])
    assert (res["found"], res["total"], res["percent"]) == (2, 4, 50.0)
    assert res["missing"] == ["currentTerm", "x|y"]
    assert sr.score_must_mention("anything", [])["percent"] is None


def test_must_not_claim_quote_radius_case_and_counts():
    text = "a" * 200 + " Uses IOCTL here " + "b" * 200 + " ioctl again"
    res = sr.score_must_not_claim(text, [{"pattern": r"\bioctl\b", "why": "w"}, {"pattern": "nomatch", "why": "n"}])
    assert (res["patterns_hit"], res["occurrences"]) == (1, 2)
    quote = res["hits"][0]["quote"]
    assert "IOCTL" in quote and len(quote) <= 80 * 2 + len("IOCTL") and quote.startswith("a") and quote.endswith("b")
    assert res["hits"][0]["why"] == "w"


def test_off_topic_heading_or_two_mentions_inside_section():
    secs = [
        {"level": 2, "title": "Kafka comparison", "text": "x"},
        {"level": 2, "title": "Clean", "text": "SPDK once. SPDK twice."},
        {"level": 2, "title": "Also clean", "text": "SPDK only once"},
    ]
    res = sr.score_off_topic(secs, ["Kafka", "SPDK"])
    assert res["sections"] == 2
    assert {(h["heading"], h["reason"]) for h in res["hits"]} == {("Kafka comparison", "in heading"), ("Clean", "2 mentions")}


def test_numbers_with_units_and_citation_availability():
    body = "Latency is 5 ms [1]. Throughput 10 Gbps and 3 cycles. Array cqe[0] and `x[1]`. See [a](http://x/64-bytes)."
    res = sr.score_numbers(body)
    assert res["total"] == 3 and res["with_citation"] == 1 and res["citations_available"] is True
    assert sr.score_numbers("Array cqe[0] and 8 bytes")["citations_available"] is False


def test_numbers_ignore_code_and_urls():
    res = sr.score_numbers("```\n64 bytes\n```\nSee https://x.org/10-ms and [t](https://y/5-ms).")
    assert res["total"] == 0


def test_table_row_shows_na_before_mp20_and_counts_after():
    base = {
        "run_id": "abc", "must_mention": {"percent": 50.0, "found": 1, "total": 2, "missing": ["a|b"]},
        "must_not_claim": {"patterns_hit": 1, "occurrences": 2}, "off_topic": {"sections": 0},
    }
    before = sr.table_row({**base, "numbers": {"total": 4, "with_citation": 0, "citations_available": False}})
    after = sr.table_row({**base, "numbers": {"total": 4, "with_citation": 3, "citations_available": True}})
    assert "4 / n/a (до MP-20)" in before and "| a/b |" in before and "4 / 3" in after


def test_find_golden_by_normalized_topic(tmp_path):
    (tmp_path / "a.yaml").write_text(yaml.safe_dump({"topic": "Raft  consensus protocol"}), encoding="utf-8")
    (tmp_path / "b.yaml").write_text(yaml.safe_dump({"topic": "Other"}), encoding="utf-8")
    assert sr.find_golden("  raft consensus   PROTOCOL ", tmp_path) == tmp_path / "a.yaml"
    assert sr.find_golden("unknown", tmp_path) is None


def test_score_report_end_to_end(tmp_path):
    run = tmp_path / "11-00_topic_abc12345"
    run.mkdir()
    (run / "report.md").write_text(REPORT, encoding="utf-8")
    golden = {"must_mention": ["nextIndex", "matchIndex"], "must_not_claim": [{"pattern": "IORING_OP_CMD", "why": "w"}],
              "off_topic": ["Kafka"], "numbers_need_citation": True, "_path": "g.yaml"}
    res = sr.score_report(run / "report.md", golden)
    assert res["run_id"] == "abc12345"
    assert res["must_mention"]["percent"] == 50.0
    assert res["must_not_claim"]["patterns_hit"] == 0  # banner and references are not scored
    assert res["off_topic"]["sections"] == 1
    assert res["numbers"]["total"] == 1 and res["numbers"]["with_citation"] == 1


# ---- the real golden files -------------------------------------------------------------------------------------------


def _goldens():
    return sorted(GOLDEN.glob("*.yaml"))


def test_golden_files_are_well_formed():
    files = _goldens()
    assert {p.stem for p in files} == {"rte_ring", "io_uring", "raft", "stm32_spi", "postgres_wal"}
    topics = set()
    for p in files:
        g = yaml.safe_load(p.read_text(encoding="utf-8"))
        for key in ("topic", "profile", "tone", "must_mention", "must_not_claim", "off_topic", "numbers_need_citation"):
            assert key in g, f"{p.name}: no {key}"
        assert g["must_mention"] and all(isinstance(t, str) for t in g["must_mention"])
        for rule in g["must_not_claim"]:
            assert rule["pattern"] and rule["why"], f"{p.name}: pattern without why"
            re.compile(rule["pattern"], re.I)
        topics.add(g["topic"])
    assert len(topics) == len(files)


def _hits(golden_name, text):
    g = sr.load_golden(GOLDEN / f"{golden_name}.yaml")
    return {h["pattern"] for h in sr.score_must_not_claim(text, g["must_not_claim"])["hits"]}


# (golden, text, number of patterns that must fire)
CASES = [
    # true positives: the wrong claims found by the reviewer (3.8 / 3.9)
    ("io_uring", "uses `IORING_OP_CMD` for NVMe", 1),
    ("io_uring", "Introduced in Linux 6.1, `IORING_OP_SEND_ZC` allows", 1),
    ("io_uring", "`IORING_OP_SENDZC` (Send Zero Copy)", 1),
    ("io_uring", "via `IORING_REGISTER_TX_CTX`", 1),
    ("io_uring", "1.  **First CQE:** Indicates the kernel has taken ownership. The application must not modify the buffer until this is received.", 1),
    ("io_uring", "    - New section: Cache Coherency", 1),
    ("raft", "the **quorum intersection property** ($W + R > N$)", 1),
    ("raft", "This majority requirement ($f = \\lfloor(N-1)/2\\rfloor$) ensures", 1),
    ("raft", 'To prevent "split votes" (where multiple candidates are elected simultaneously in the same term)', 1),
    ("stm32_spi", "$$f_{SPI} = \\frac{f_{PCLK}}{BR}$$", 1),
    ("stm32_spi", "the divisor range is typically 2 to 16", 1),
    ("stm32_spi", "| **I2SPR** | 0x10 | SPI I2S Prescaler Register |", 1),
    ("stm32_spi", "The `FRXTH` (FIFO Receive Threshold) bit in `CR2`", 1),
    ("stm32_spi", "the divider is 2^BR", 1),
    ("stm32_spi", "RXONLY is bit 10 of CR2", 1),
    ("stm32_spi", "SSOE in CR1 enables", 1),
    ("rte_ring", "specifically in `librte_ring.h`", 1),
    ("rte_ring", "call rte_ring_set_water_mark() to set the limit", 1),
    ("postgres_wal", "wal_compression = enable is set", 1),
    ("postgres_wal", "if a page is found to be corrupted (checksum failure), PostgreSQL uses the full page image from the WAL", 1),
    ("postgres_wal", "`wal_sync_method = open_datasync`), PostgreSQL bypasses the kernel page cache entirely", 1),
    ("postgres_wal", "`fsync_writethrough`: Forces a write-through of the disk cache, bypassing the OS page cache entirely", 1),
    # true negatives: correct statements near the same words must not fire
    ("io_uring", "`IORING_OP_URING_CMD` passes NVMe commands; `IORING_OP_SEND_ZC` arrived in Linux 6.0", 0),
    ("io_uring", "io_uring submits requests through an ioctl on the ring fd", 1),
    ("io_uring", "Unlike ioctl-based drivers, io_uring needs no per-request syscall", 0),
    ("raft", "In a cluster of $N$ nodes, it can tolerate $f = \\lfloor(N-1)/2\\rfloor$ failures. Dynamo uses $W + R > N$.", 0),
    ("raft", "Split Votes: If two candidates start elections simultaneously and neither receives a majority, it times out.", 0),
    ("stm32_spi", "$f_{SPI} = f_{PCLK} / 2^{BR+1}$ and 2^(BR+1); divisors 2 to 256; SSOE is in CR2 while RXONLY is in CR1", 0),
    ("stm32_spi", "CR1: RXONLY (bit 10); CR2: SSOE (bit 2)", 0),
    ("rte_ring", "rte_ring_set_water_mark() was removed in 17.05 and replaced", 0),
    ("postgres_wal", "wal_compression = on; the default is fdatasync; checkpoint_completion_target defaults to 0.9", 0),
    ("postgres_wal", "The 64-bit LSN is logically split into two 32-bit segments", 0),
]


@pytest.mark.parametrize("golden,text,expected", CASES)
def test_golden_patterns_fire_on_known_errors_and_stay_quiet_on_correct_text(golden, text, expected):
    assert len(_hits(golden, text)) == expected
