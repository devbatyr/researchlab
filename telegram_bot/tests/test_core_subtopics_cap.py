"""A1 (core 0.3.23): a ceiling on the context of the construct_subtopics call; patch 24."""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
for name in ("researchlab_cache", "researchlab_context"):
    spec = importlib.util.spec_from_file_location(name, EXT / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
rc, cache = sys.modules["researchlab_context"], sys.modules["researchlab_cache"]

LWN = "https://lwn.net/Articles/879724"
MAIL = "https://mails.dpdk.org/archives/dev/2019-January/123477.html"


def chunk(url: str, n: int, size: int = 1000, title: str = "T") -> str:
    return f"Source: {url}\nTitle: {title}\nContent: part {n} " + ("x" * size) + "\n"


@pytest.fixture(autouse=True)
def _clear():
    rc.take_subtopics_cap()
    yield
    rc.take_subtopics_cap()


def test_a_long_context_is_cut_to_the_ceiling_at_a_chunk_border():
    data = "\n".join(chunk(f"https://man7.org/p{i}", i) for i in range(30))  # ~31 000 characters
    out = rc.cap_subtopics_context(data, 10000)
    assert len(out) <= 10000 and out.endswith("x\n")
    chunks = rc.parse_chunks(out)[1]
    assert 5 <= len(chunks) < 30 and all(c["body"].rstrip().endswith("x" * 50) for c in chunks)  # every kept chunk is whole
    assert [c["url"] for c in chunks] == [f"https://man7.org/p{i}" for i in range(len(chunks))]  # the order is kept
    assert rc.take_subtopics_cap() == {"before": len(data), "after": len(out), "cap": 10000}


def test_weak_types_go_behind_the_others_and_are_cut_first():
    data = "\n".join([chunk(LWN, 0), chunk(MAIL, 1, title="[PATCH] ring: x")] + [chunk(f"https://man7.org/p{i}", i) for i in range(6)])
    out = rc.cap_subtopics_context(data, 6500)
    urls = [c["url"] for c in rc.parse_chunks(out)[1]]
    assert urls[:3] == [f"https://man7.org/p{i}" for i in range(3)] and LWN not in urls and MAIL not in urls
    most = [c["url"] for c in rc.parse_chunks(rc.cap_subtopics_context(data, 8000))[1]]  # one chunk too many: the last weak one goes
    assert most.index(LWN) > most.index("https://man7.org/p5") and MAIL not in most  # the article sits behind every ordinary chunk


def test_a_short_context_is_unchanged_and_zero_means_no_ceiling():
    short = chunk("https://man7.org/a", 1, 200)
    assert rc.cap_subtopics_context(short, 40000) == short and rc.take_subtopics_cap() == {}
    long = "\n".join(chunk(f"https://man7.org/p{i}", i) for i in range(60))
    assert rc.cap_subtopics_context(long, 0) == long and rc.take_subtopics_cap() == {}


def test_the_default_is_40000_and_the_env_overrides_it(monkeypatch):
    long = "\n".join(chunk(f"https://man7.org/p{i}", i) for i in range(60))  # ~61 000
    monkeypatch.delenv("SUBTOPICS_CONTEXT_CHARS", raising=False)
    assert len(rc.cap_subtopics_context(long)) <= 40000
    monkeypatch.setenv("SUBTOPICS_CONTEXT_CHARS", "20000")
    assert len(rc.cap_subtopics_context(long)) <= 20000
    monkeypatch.setenv("SUBTOPICS_CONTEXT_CHARS", "0")
    assert rc.cap_subtopics_context(long) == long
    monkeypatch.setenv("SUBTOPICS_CONTEXT_CHARS", "bogus")
    assert len(rc.cap_subtopics_context(long)) <= 40000


def test_a_text_without_headers_is_cut_at_a_line_border():
    text = "\n".join("line %04d " % i + "y" * 90 for i in range(300))
    out = rc.cap_subtopics_context(text, 5000)
    assert len(out) <= 5000 and out.endswith("y" * 90) and text.startswith(out)


def test_context_stats_carry_the_before_and_after_of_the_subtopics_call():
    data = "\n".join(chunk(f"https://man7.org/p{i}", i) for i in range(30))
    capped = rc.cap_subtopics_context(data, 10000)
    r = rc.build_context(chunk("https://man7.org/a", 1, 300), None, {}, 49152, 4)
    assert r["stats"]["subtopics_context_chars"] == {"before": len(data), "after": len(capped), "cap": 10000}
    r2 = rc.build_context(chunk("https://man7.org/a", 1, 300), None, {}, 49152, 4)
    assert r2["stats"]["subtopics_context_chars"] is None  # reported once


def test_the_cache_key_of_the_subtopics_does_not_depend_on_the_data():
    assert cache.subtopics_key("Raft") == cache.subtopics_key("Raft")
    assert cache.subtopics_key("Raft") != cache.subtopics_key("Raft2")
    import inspect

    assert list(inspect.signature(cache.subtopics_key).parameters) == ["task"]  # a recording replays whatever the capped data is


def _patch(pid):
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "apply":
            a = node.value.args
            if isinstance(a[1], ast.Constant) and a[1].value == pid:
                return a[2].value, a[3].value
    raise AssertionError(pid)


def test_patch_24_anchors_on_the_payload_and_caps_the_data_before_it():
    old, new = _patch("patch_24_subtopics_context_cap")
    assert old in new and "_cap_subtopics_context(data)" in new
    assert new.index("data = _cap_subtopics_context(data)") < new.index("_payload = {")
    src = "async def f(task, data):\n    try:\n" + old + '\n            "subtopics": [],\n        }\n'
    patched = src.replace(old, "# researchlab-patch:patch_24_subtopics_context_cap\n" + new, 1)
    assert "researchlab-patch:patch_24" in patched and patched.count("_cap_subtopics_context(data)") == 1
