"""2.2 (core 0.3.24): the release named in the text of a page, copies of a product's manual on other hosts, archives of mailing lists."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
spec = importlib.util.spec_from_file_location("researchlab_context", EXT / "researchlab_context.py")
assert spec and spec.loader
rc = importlib.util.module_from_spec(spec)
sys.modules["researchlab_context"] = rc
spec.loader.exec_module(rc)

from app.domain.profiles import get_profile  # noqa: E402

P = get_profile("systems")
TIERS = {k: P[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}
INTEL = "https://cdrdv2-public.intel.com/777314/dpdk-programmers-guide.pdf"
OFFICIAL = "https://doc.dpdk.org/guides/prog_guide/ring_lib.html"
BODY = "x" * 150


def chunk(url, body, title="T"):
    return f"Source: {url}\nTitle: {title}\nContent: {body}\n"


@pytest.mark.parametrize("text,want", [
    ("Programmer's Guide, Release 2.0.0\nbody", "2.0.0"),
    ("Programmer’s Guide Release 2.0.0 April 24, 2015 CONTENTS", "2.0.0"),
    ("Release 17.05 May 22, 2017", "17.05"),
    ("Reference Manual Version 9.4.1", "9.4.1"),
    ("PostgreSQL 9.5 WAL format", None),
    ("the release 5 of the plan", None),
    ("Data Plane Development Kit 21.02.0 documentation", None),
])
def test_text_version(text, want):
    assert rc.text_version(text) == want


def test_family_cut_applies_to_a_copy_on_another_host():
    assert rc.family_old(INTEL, "2.0.0") is True and rc.family_old(INTEL, "21.02") is False
    assert rc.family_old("https://mirror.example.org/postgres-admin-guide.pdf", "9.5") is True
    assert rc.family_old("https://example.org/raft.pdf", "1.0") is False and rc.family_old(INTEL, None) is False


@pytest.mark.parametrize("url", [
    "https://www.postgresql.org/message-id/142418c4-5db1-4221-a0a4-cd8aa9a17e83%40postgrespro.ru",
    "https://www.postgresql.org/list/pgsql-hackers/since/202401010000/",
    "https://lore.kernel.org/io-uring/abc@kernel.dk/", "https://lkml.org/lkml/2022/1/1/1", "https://marc.info/?l=linux-kernel&m=1",
    "https://www.mail-archive.com/dev@dpdk.org/msg1.html", "https://mails.dpdk.org/archives/dev/2019-January/123477.html",
    "https://lists.freebsd.org/archives/freebsd-net/2021/x.html", "https://groups.google.com/g/raft-dev/c/x",
    "https://sourceware.org/pipermail/libc-alpha/2022/1.html", "https://inbox.sourceware.org/gcc/x/",
])
def test_mail_archives(url):
    from app.domain.source_meta import source_type

    assert rc.is_mail_archive(url) or source_type(url) == "mailing-list"  # the new rules or the ones source_meta already has


@pytest.mark.parametrize("url", [
    "https://www.postgresql.org/docs/current/wal-intro.html", "https://www.postgresql.org/about/", "https://man7.org/linux/man-pages/man2/eventfd.2.html",
    "https://lwn.net/Articles/879724", "https://doc.dpdk.org/guides/prog_guide/ring_lib.html", "https://raft.github.io/raft.pdf",
])
def test_not_mail_archives(url):
    assert rc.is_mail_archive(url) is False


def test_new_hosts_and_paths_are_mailing_list_in_the_header_and_go_last():
    msg = "https://www.postgresql.org/message-id/142418c4-5db1-4221-a0a4-cd8aa9a17e83%40postgrespro.ru"
    ctx = chunk(msg, "Re: Built-in Raft replication. " + BODY, "Re: Built-in Raft replication") + "\n" + chunk("https://man7.org/a", BODY + " one") + "\n" + chunk("https://raft.github.io/raft.pdf", BODY + " two")
    r = rc.build_context(ctx, TIERS, {}, 49152, 4)
    heads = [ln for ln in r["text"].splitlines() if ln.startswith("[")]
    assert heads[-1].startswith(f"[3] Source: {msg}") and "Type: mailing-list (proposal, may not be merged)" in heads[-1]
    assert r["stats"]["weak_chunks"]["in_context"] == 1


def test_a_copy_of_the_old_guide_is_dropped_as_an_old_version_and_the_official_page_stays():
    ctx = (chunk(INTEL, "Programmer’s Guide Release 2.0.0 April 24, 2015 CONTENTS 1 Introduction " + BODY)
           + "\n" + chunk(INTEL, "5.3.2 Water Marking\nThe ring can have a high water mark (threshold). " + BODY)  # this chunk names no release
           + "\n" + chunk(OFFICIAL, "6.3.1. Name. A ring is identified by a unique name. " + BODY, "6. Ring Library"))
    r = rc.build_context(ctx, TIERS, {}, 49152, 4)
    assert "Water Marking" not in r["text"] and "cdrdv2" not in r["text"] and OFFICIAL in r["text"]
    assert r["dropped_old_versions"] == [{"url": INTEL, "version": "2.0.0", "kept_url": None}]
    assert "| Type: docs" in r["text"] and "Version: 2.0.0" not in r["text"]  # the official page keeps its header without a made-up version


def test_a_page_with_a_release_in_its_text_gets_a_version_but_is_not_dropped_without_a_cut():
    url = "https://infocenter.example.com/guide/lsn.html"
    r = rc.build_context(chunk(url, "RADIUS Attributes Reference Guide, Release 22.5 " + BODY), TIERS, {}, 49152, 4)
    assert f"[1] Source: {url} | Tier: community | Type: other | Version: 22.5" in r["text"] and r["dropped_old_versions"] == []


def test_official_pages_keep_their_headers():
    pages = ["https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html", "https://man7.org/linux/man-pages/man2/eventfd.2.html",
             "https://www.postgresql.org/docs/current/wal-intro.html", "https://docs.kernel.org/x.html"]
    r = rc.build_context("\n".join(chunk(u, f"Page {i}. " + BODY) for i, u in enumerate(pages)), TIERS, {}, 49152, 4)
    heads = {ln.split(" | ")[0].split("Source: ")[1]: ln for ln in r["text"].splitlines() if ln.startswith("[")}
    assert "Type: docs" in heads[pages[0]] and "Version: 21.02" in heads[pages[0]] and "Type: docs" in heads[pages[1]] and "Type: docs" in heads[pages[2]]
    assert "mailing-list" not in r["text"] and r["dropped_old_versions"] == []
