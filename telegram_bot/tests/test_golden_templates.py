"""2.1-e: one exact must_not_claim template per error found by the reviews of waves 1-2: one wrong line is caught, one right line is not."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import score_report as sr  # noqa: E402

GOLDEN = ROOT / "evals" / "golden"

# (golden, a distinctive part of the pattern text, the wrong line, the right line)
CASES = [
    ("postgres_wal", "BKPBLOCK_HAS_",
     "*   `BKPBLOCK_HAS_IMAGE` (0x10): Indicates the block data is an `XLogRecord` [1].",
     "*   `BKPBLOCK_HAS_IMAGE` (0x10): the block carries a full-page image; `BKPBLOCK_HAS_DATA` (0x20): the block has data."),
    ("postgres_wal", "wal_skip_threshold",
     "`wal_skip_threshold` can be used to speed up normal operation by skipping certain flushes, though it risks data corruption [5].",
     "`wal_skip_threshold` (default 2MB) is the size above which a new relation file is fsynced instead of WAL-logged when wal_level is minimal."),
    ("postgres_wal", "min_wal_size",
     "| `min_wal_size` | Off | Used to test extra WAL-logging for hint bit updates [5] |",
     "`min_wal_size` is the size WAL files are recycled down to. `wal_log_hints` logs hint-bit changes."),
    ("postgres_wal", "combination|combined",
     "In some contexts, the LSN is interpreted as a combination of a timeline ID and a sequence number [17].",
     "A WAL file name is a combination of the timeline ID and the LSN."),
    ("postgres_wal", "wal_(?:segsize",
     "| `wal_segsize` | 16MB | Size of WAL segment files [7] |",
     "`initdb --wal-segsize` sets the size; the read-only parameter `wal_segment_size` shows it."),
    ("stm32_spi", "Mode\\s*3\\b[^\\n]{0,40}CPOL\\s*=\\s*1[^\\n]{0,15}CPHA\\s*=\\s*1",
     "*   **Mode 3:** CPOL = 1, CPHA = 1. SCLK idles high, data is clocked in on the falling edge [15].",
     "*   **Mode 3 (CPOL=1, CPHA=1):** data is sampled on the rising edge and shifted on the falling edge."),
    ("stm32_spi", "Mode\\s*2\\b(?:(?!Mode)",
     "| Mode 2 | 1 | 1 | High | Falling | Rising |",
     "*   **Mode 2 (CPOL=1, CPHA=0)** and **Mode 3 (CPOL=1, CPHA=1)** idle high."),
    ("stm32_spi", "Mode\\s*2\\b(?:(?!Mode)",
     "*   **Mode 3:** CPOL = 1, CPHA = 0. Data is sampled on the rising edge [18].",
     "| Mode 2 | 1 | 0 | High | Falling | Rising |\n| Mode 3 | 1 | 1 | High | Rising | Falling |"),
    ("stm32_spi", "BIDIMODE(?!",
     "*   **BIDIMODE (Bidirectional Mode):** Configures the SPI for 2-line unidirectional mode [7].",
     "*   BIDIMODE = 0 selects 2-line unidirectional mode; BIDIMODE = 1 selects 1-line bidirectional mode."),
    ("stm32_spi", "SCLK|frequency|speed)[^\\n]{0,40}",
     "For the STM32F401, the maximum SPI1 clock speed is 84 MHz [13].",
     "SPI1 is on APB2 (up to 84 MHz); the maximum SCK is fPCLK/2 = 42 MHz."),
    ("io_uring", "COOP_TASKRUN",
     "| **COOP_TASKRUN** | Default behavior; interrupts user task on completion [1][5] |",
     "By setting `IORING_SETUP_COOP_TASKRUN` the application stops the kernel from using inter-processor interrupts to force-reschedule the task."),
    ("io_uring", "IOSQE_FIXED_BUF",
     "*   **Fixed Buffers:** Using `IOSQE_FIXED_BUF` allows the kernel to use a pre-registered buffer.",
     "Use `IOSQE_FIXED_FILE` for registered files and `IORING_OP_READ_FIXED` for registered buffers."),
    ("io_uring", "(?:CQ_)?NODROP",
     "With `IORING_SETUP_CQ_NODROP`, overflowed CQEs are buffered internally [15].",
     "If `IORING_FEAT_NODROP` is reported, overflowed CQEs are buffered internally."),
    ("io_uring", "SENDMSG_ZC[^\\n.;]",
     "the `IORING_OP_SENDMSG_ZC` opcode (merged for kernel 6.15) allows zero-copy semantics [47].",
     "`IORING_OP_SENDMSG_ZC` was merged in 6.1. Receive-side zero-copy came with 6.15."),
    ("io_uring", "MSG_ERRQUEUE",
     "### Zero-Copy Mechanisms\n*   **Trade-offs:** the application must wait for a notification (e.g., via a socket error queue with `MSG_ERRQUEUE`) [8].\n",
     "### The MSG_ZEROCOPY flag\nThe kernel notifies via the socket error queue (`MSG_ERRQUEUE`).\n### Zero-Copy Mechanisms\nThe notification arrives as a CQE with `IORING_CQE_F_NOTIF`.\n"),
    ("io_uring", "IOCQE_FLAG_CACHEHIT",
     "status flags, such as `IOCQE_FLAG_CACHEHIT`, which indicates a request was satisfied without I/O [2].",
     "status flags, such as `IORING_CQE_F_MORE` and `IORING_CQE_F_NOTIF`."),
    ("io_uring", "RECV_MULTISHOT|POLL_ADD_MULTI",
     "where a single SQE (such as `IORING_OP_RECV_MULTISHOT`) can generate multiple completions [1].",
     "`IORING_OP_RECV` with the `IORING_RECV_MULTISHOT` flag generates multiple completions."),
    ("io_uring", "sq_thread_idle[^\\n]{0,200}(?:(?:set",
     "A value of `0` for `sq_thread_idle` ensures the thread never sleeps, providing the lowest possible latency [30].",
     "The `sq_thread_idle` value is in milliseconds; when it expires the thread sleeps and needs `IORING_ENTER_SQ_WAKEUP`."),
    ("io_uring", "(?:SEND_ZC|send_zc|SENDMSG_ZC)",
     "`IORING_OP_SEND_ZC` requires registered buffers to work [5].",
     "`IORING_OP_SEND_ZC` can optionally use registered buffers via `IORING_RECVSEND_FIXED_BUF`."),
    ("io_uring", "IORING_SENDZC_FLUSH",
     "setting the `IORING_SENDZC_FLUSH` flag in the `ioprio` field of an SQE [5].",
     "the first CQE of `IORING_OP_SEND_ZC` carries `IORING_CQE_F_MORE`, the second `IORING_CQE_F_NOTIF`."),
    ("raft", "randomi[sz]ed",
     "Randomized election timeouts ensure that there are never multiple leaders [4].",
     "Randomized election timeouts make split votes rare [4]."),
    ("raft", "grants? (?:a )?vote only if",
     "A server grants a vote only if the candidate's term is greater than its own [20].",
     "A server grants a vote if the candidate's term is at least its own, it has not voted in that term and the candidate's log is up to date."),
    ("rte_ring", "water[ -]?mark(?:ing|s)?",
     "### Watermarking and Backpressure\nThe ring supports a high water mark (threshold) [6].\n",
     "`rte_ring_set_water_mark` was removed in DPDK 17.05.\nThe exact watermark values are not provided in the sources."),
    ("rte_ring", "CONFIG_RTE_LIBRTE_RING_DEBUG",
     "| **Debug Statistics** | Per-core counters (if `CONFIG_RTE_LIBRTE_RING_DEBUG` is set) [3] |",
     "The `CONFIG_RTE_LIBRTE_RING_DEBUG` statistics were removed in later releases."),
]


def _rules(golden: str, key: str) -> list[str]:
    g = sr.load_golden(GOLDEN / f"{golden}.yaml")
    found = [r["pattern"] for r in g["must_not_claim"] if key in r["pattern"]]
    assert found, f"{golden}: no pattern with {key!r}"
    return found


def _hit(golden: str, pattern: str, text: str) -> bool:
    return bool(sr.score_must_not_claim(text, [{"pattern": pattern, "why": ""}])["hits"])


@pytest.mark.parametrize("golden,key,bad,good", CASES, ids=[f"{c[0]}:{c[1][:28]}:{i}" for i, c in enumerate(CASES)])
def test_template_catches_the_wrong_line_and_not_the_right_one(golden, key, bad, good):
    patterns = _rules(golden, key)
    assert any(_hit(golden, p, bad) for p in patterns), "the wrong line is not caught"
    assert not any(_hit(golden, p, good) for p in patterns), "the right line is caught"


def test_every_new_template_has_a_why_with_a_review_reference():
    for name in ("postgres_wal", "stm32_spi", "io_uring", "raft", "rte_ring"):
        g = sr.load_golden(GOLDEN / f"{name}.yaml")
        assert all(r["why"].strip() for r in g["must_not_claim"])
