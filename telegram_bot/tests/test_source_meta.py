"""Wave 2, PW-0.2: tier, type, version and document key on real URLs from the traces of waves 0-1."""

import pytest

from app.domain.profiles import get_profile
from app.domain.source_meta import (
    doc_key,
    is_old_marker,
    source_type,
    tier,
    version,
    version_key,
)

SYSTEMS = get_profile("systems")
HARDWARE = get_profile("hardware")
LOCAL_AI = get_profile("local_ai")
DD = get_profile("due_diligence")
GENERAL = get_profile("general")


# ---- PW-0.2: real URLs ----------------------------------------------------------------------------------------------------
# (url, title, profile, tier, type, version) - titles as the scraper stored them; text only where the rule needs it.

CASES = [
    ("https://doc.dpdk.org/api-1.7/rte__ring_8h.html", "DPDK: lib/librte_ring/rte_ring.h File Reference", SYSTEMS, "primary", "docs", "1.7"),
    ("https://doc.dpdk.org/api-1.8/rte__ring_8h.html", "DPDK: lib/librte_ring/rte_ring.h File Reference", SYSTEMS, "primary", "docs", "1.8"),
    ("https://doc.dpdk.org/api/rte__ring_8h.html", "DPDK: lib/ring/rte_ring.h File Reference", SYSTEMS, "primary", "docs", None),
    ("https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html", "7. Ring Library — Data Plane Development Kit 21.02.0 documentation", SYSTEMS, "primary", "docs", "21.02"),
    ("https://doc.dpdk.org/guides/prog_guide/ring_lib.html", "6. Ring Library — Data Plane Development Kit 26.07.0 documentation", SYSTEMS, "primary", "docs", "26.07.0"),
    ("http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html", "4. Ring Library — Data Plane Development Kit 16.04.0 documentation", SYSTEMS, "secondary", "docs", "16.04"),
    ("http://mails.dpdk.org/archives/dev/2014-March/001741.html", "[dpdk-dev] memory barriers in rte_ring", SYSTEMS, "community", "mailing-list", "2014"),
    ("https://dev.dpdk.narkive.com/iPnSGo2f/dpdk-patch-ring-fix-c11-memory-ordering-issue", "[dpdk-dev] [PATCH] ring: fix c11 memory ordering issue", SYSTEMS, "community", "mailing-list", None),
    ("https://lkml.indiana.edu/hypermail/linux/kernel/0902.0/01759.html", "Linux-Kernel Archive: Re: [patch/rfc] eventfd semaphore-like behavior", SYSTEMS, "community", "mailing-list", None),
    ("https://lore.kernel.org/io-uring/20220101000000.1-1-x@y/T/", "[RFC 0/3] io_uring: zero-copy tx", SYSTEMS, "primary", "mailing-list", None),
    ("https://lwn.net/Articles/810414", "The rapid growth of io_uring [LWN.net]", SYSTEMS, "secondary", "other", None),
    ("https://lwn.net/Articles/1049130", "fuse/io-uring: add kernel-managed buffer rings and zero-copy [LWN.net]", SYSTEMS, "secondary", "other", None),
    ("https://man7.org/linux/man-pages/man2/io_uring_setup.2.html", "io_uring_setup(2) - Linux manual page", SYSTEMS, "primary", "docs", None),
    ("https://docs.kernel.org/networking/msg_zerocopy.html", "MSG_ZEROCOPY — The Linux Kernel  documentation", SYSTEMS, "primary", "docs", None),
    ("https://www.kernel.org/doc/html/v5.6/core-api/pin_user_pages.html", "pin_user_pages() and related calls — The Linux Kernel  documentation", SYSTEMS, "primary", "docs", "5.6"),
    ("https://www.postgresql.org/docs/8.1/runtime-config-wal.html", "PostgreSQL: Documentation: 8.1: Write Ahead Log", SYSTEMS, "primary", "docs", "8.1"),
    ("https://www.postgresql.org/docs/current/wal-internals.html", "PostgreSQL: Documentation: 18: 28.6. WAL Internals", SYSTEMS, "primary", "docs", "current"),
    ("https://wiki.postgresql.org/wiki/Full_page_writes", "Full page writes - PostgreSQL wiki", SYSTEMS, "primary", "other", None),
    ("https://www.interdb.jp/pg/pgsql09/04.html", "9.4. Internal Layout of XLOG Record :: Hironobu SUZUKI @ InterDB", SYSTEMS, "community", "other", None),
    ("https://github.com/torvalds/linux/blob/master/fs/eventfd.c", "linux/fs/eventfd.c at master · torvalds/linux · GitHub", SYSTEMS, "secondary", "source", None),
    ("https://docs.rs/io-uring/latest/io_uring/struct.Submitter.html", "Submitter in io_uring - Rust", SYSTEMS, "primary", "docs", "latest"),
    ("https://www.st.com/resource/en/reference_manual/rm0090-stm32f405415-stm32f407417-stm32f427437-and-stm32f429439-advanced-armbased-32bit-mcus-stmicroelectronics.pdf",
     "RM0090 Reference manual STM32F405/415 Rev 19", HARDWARE, "primary", "docs", "Rev 19"),
    ("https://community.st.com/stm32-mcus-products-25/spi-timing-117617", "SPI timing | Community", HARDWARE, "community", "forum", None),
    ("https://www.signalintegrityjournal.com/articles/967-introduction-to-spi-interface", "Introduction to SPI Interface | 2018-09-18  | Signal Integrity Journal", HARDWARE, "community", "blog", None),
    ("https://www.ti.com/video/6246789954001", "SPI communications timing | Video | TI.com", HARDWARE, "primary", "other", None),
    ("https://github.com/Traumflug/Teacup_Firmware/blob/master/spi-stm32.c", "Teacup_Firmware/spi-stm32.c at master · Traumflug/Teacup_Firmware · GitHub", HARDWARE, "secondary", "source", None),
    ("https://chelseatroy.com/2020/08/24/raft-8-log-replication-part-3", "Raft 9: Log Replication, Part 3 – Chelsea Troy", SYSTEMS, "community", "other", "2020"),
    ("https://dev.to/dhanani_ansh/distributed-systems-and-raft-consensus-24c3", "Distributed Systems and Raft Consensus - DEV Community", SYSTEMS, "community", "blog", None),
    ("https://arxiv.org/html/2004.05074v2", "Paxos vs Raft: Have we reached consensus on distributed consensus?", LOCAL_AI, "primary", "other", None),
    ("https://www.youtube.com/watch?v=abc", "Raft explained - YouTube", SYSTEMS, "deny", "other", None),
    ("https://x.com/someone/status/1", "post", SYSTEMS, "deny", "other", None),
    ("https://www.pinterest.co.uk/pin/123/", "pin", HARDWARE, "deny", "other", None),
    ("https://www.chipdip.ru/product/stm32f407vgt6", "STM32F407VGT6 купить", HARDWARE, "deny", "other", None),
    ("https://otvertka.kz/spi", "SPI", HARDWARE, "deny", "other", None),
    ("https://dreamy-noether-22777e.netlify.app/guides/prog_guide/ring_lib.html", "Ring Library — Data Plane Development Kit documentation", SYSTEMS, "deny", "docs", None),
    ("https://stackoverflow.com/questions/1/spi", "How does SPI work", HARDWARE, "community", "forum", None),
    ("https://www.reddit.com/r/embedded/comments/x", "SPI question", HARDWARE, "community", "forum", None),
    ("https://blog.csdn.net/u1/article/details/1", "SPI", HARDWARE, "community", "forum", None),
    ("https://www.emergentmind.com/topics/linux-io_uring", "Linux io_uring", SYSTEMS, "deny", "other", None),
    ("https://example.com/page", "A page", GENERAL, "community", "other", None),
]


@pytest.mark.parametrize("url,title,profile,exp_tier,exp_type,exp_version", CASES, ids=[c[0][8:60] for c in CASES])
def test_tier_type_version_on_real_urls(url, title, profile, exp_tier, exp_type, exp_version):
    assert tier(url, profile) == exp_tier
    assert source_type(url, title) == exp_type
    assert version(url, title) == exp_version


def test_there_are_at_least_twenty_real_urls():
    assert len(CASES) >= 20


def test_lwn_rfc_is_a_mailing_list_by_title_or_body_text_only():
    url = "https://lwn.net/Articles/879724"
    assert source_type(url, "Zero-copy network transmission with io_uring [LWN.net]") == "other"
    assert source_type(url, "[RFC] Zero-copy network transmission with io_uring [LWN.net]") == "mailing-list"
    assert source_type(url, "Zero-copy network transmission with io_uring [LWN.net]", "This is the third RFC posting of the patch set") == "mailing-list"
    assert source_type(url, "Zero-copy network transmission with io_uring [LWN.net]", "The patches were merged in 6.0") == "other"
    assert source_type("https://lwn.net/Articles/776703", "Ringing in a new asynchronous I/O API [LWN.net]", "Jens posted a proposal") == "mailing-list"


def test_tier_without_a_profile_is_community_and_subdomains_follow_the_profile():
    assert tier("https://docs.kernel.org/x.html") == "community"
    assert tier("https://lore.kernel.org/x", SYSTEMS) == "primary"  # a subdomain of kernel.org
    assert tier("https://foo.readthedocs.io/en/latest/", SYSTEMS) == "secondary"
    assert tier("https://www.st.com/x", DD) == "community"  # due_diligence has no primary


def test_version_title_fallbacks_and_url_wins():
    assert version("https://x.org/a.pdf", "RM0090 Reference manual Rev 19") == "Rev 19"
    assert version("https://x.org/a", "Foo v2.4 guide") == "2.4"
    assert version("https://x.org/v2.4/a", "Foo 3.0 documentation") == "2.4"
    assert version("https://x.org/stable/a", "") == "stable"
    assert version("https://x.org/a", "") is None
    assert version("https://arxiv.org/html/2512.04859v1", "x") is None  # a paper revision is not a document version


def test_version_order_and_old_marker():
    assert version_key("1.7") < version_key("16.04") < version_key("26.07.0") < version_key("latest") == version_key(None)
    assert is_old_marker("https://doc.dpdk.org/api-1.7/x.html", "1.7") is True
    assert is_old_marker("http://dpdk.readthedocs.org/en/v16.04/x.html", "16.04") is True
    assert is_old_marker("https://doc.dpdk.org/guides-21.02/x.html", "21.02") is False
    assert is_old_marker("https://www.postgresql.org/docs/8.1/x.html", "8.1") is True  # R-0.3: PostgreSQL below 14
    assert is_old_marker("https://www.postgresql.org/docs/13/x.html", "13") is True
    assert is_old_marker("https://www.postgresql.org/docs/14/x.html", "14") is False
    assert is_old_marker("https://www.postgresql.org/docs/18/x.html", "18") is False
    assert is_old_marker("https://www.postgresql.org/docs/current/x.html", "current") is False
    assert is_old_marker("https://example.org/docs/8.1/x.html", "8.1") is False
    assert is_old_marker("https://doc.dpdk.org/api/x.html", None) is False


def test_doc_key_is_the_same_for_all_versions_of_a_document():
    keys = {
        doc_key("https://doc.dpdk.org/api-1.7/rte__ring_8h.html"),
        doc_key("https://doc.dpdk.org/api-1.8/rte__ring_8h.html"),
        doc_key("https://doc.dpdk.org/api/rte__ring_8h.html?x=1#frag"),
    }
    assert keys == {"doc.dpdk.org/api/rte__ring_8h.html"}
    assert doc_key("https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html") == doc_key("https://doc.dpdk.org/guides/prog_guide/ring_lib.html")
    assert doc_key("http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html") == doc_key("http://dpdk.readthedocs.io/en/v17.11/prog_guide/ring_lib.html")
    assert doc_key("http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html") == doc_key("https://doc.dpdk.org/guides/prog_guide/ring_lib.html") == "doc.dpdk.org/guides/prog_guide/ring_lib.html"  # R-1.3
    assert doc_key("https://dpdk.readthedocs.io/en/latest/prog_guide/ring_lib.html") == "doc.dpdk.org/guides/prog_guide/ring_lib.html"
    assert doc_key("https://eventfd.readthedocs.org/en/latest") == "eventfd.readthedocs/"  # other projects keep their own host
    assert doc_key("https://www.kernel.org/doc/html/v5.6/core-api/pin_user_pages.html") == doc_key("https://docs.kernel.org/core-api/pin_user_pages.html")
    assert doc_key("https://www.postgresql.org/docs/8.1/runtime-config-wal.html") == doc_key("https://www.postgresql.org/docs/current/runtime-config-wal.html")
    assert doc_key("https://docs.rs/io-uring/latest/io_uring/struct.Submitter.html") == doc_key("https://docs.rs/io-uring/0.7.1/io_uring/struct.Submitter.html")


def test_doc_key_keeps_distinct_documents_apart():
    assert doc_key("https://lwn.net/Articles/879724") != doc_key("https://lwn.net/Articles/776703")
    assert doc_key("https://chelseatroy.com/2020/08/24/raft-8") != doc_key("https://chelseatroy.com/2021/08/24/raft-8")
    assert doc_key("https://man7.org/linux/man-pages/man2/eventfd.2.html") != doc_key("https://man7.org/linux/man-pages/man2/io_uring_setup.2.html")
    assert doc_key("https://www.example.org/docs/index.html") == doc_key("https://example.org/docs")
