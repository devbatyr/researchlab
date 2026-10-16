"""R-1.1: the degenerate-loop detector of the core (patch 13a) and its verbatim copy in scripts/replay_writer.py.

Both implementations run against the same fixtures; one test pins the copies to the same text. Real reports of
outputs/replay (not in git) are scanned when the folder is available (`make test` does not mount it; mount it at
/outputs to run that check).
"""

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / "scripts" / "patch_server_utils.py"
REPLAY = ROOT / "scripts" / "replay_writer.py"

_spec = importlib.util.spec_from_file_location("replay_writer", REPLAY)
assert _spec and _spec.loader, f"{REPLAY} not found"
rw = importlib.util.module_from_spec(_spec)
sys.modules["replay_writer"] = rw
_spec.loader.exec_module(rw)


def _core_snippet() -> str:
    for node in ast.parse(PATCH.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "base_new_13a":
            return ast.literal_eval(node.value).rsplit("def _check_pkg", 1)[0]
    raise AssertionError("patch 13a not found")


_core_ns: dict = {}
exec(compile(_core_snippet(), "patch_13a", "exec"), _core_ns)

IMPLEMENTATIONS = {"core": _core_ns["degenerate_cut"], "replay": rw.degenerate_cut}
RULE2 = {"core": _core_ns["_repeated_lines_cut"], "replay": rw._repeated_lines_cut}


@pytest.fixture(params=sorted(IMPLEMENTATIONS))
def cut(request):
    return IMPLEMENTATIONS[request.param]


@pytest.fixture(params=sorted(RULE2))
def block_cut(request):
    return RULE2[request.param]


PROSE = "The ring keeps a head and a tail index; producers advance prod.head with a CAS loop. " * 30
TABLE_NA = "| Parameter | A | B |\n|---|---|---|\n" + "".join(f"| row {i} | N/A | N/A |\n" for i in range(300))

CLEAN = {
    "prose": PROSE,
    "separator_15_cols": "|" + "---|" * 15,
    "separator_30_cols_spaced": "| " + " | ".join(["---"] * 30) + " |",
    "rule_80_equals": "Title\n" + "=" * 80 + "\ntext",
    "rule_80_dashes": "-" * 80,
    "499_equals": "=" * 499,
    "wide_row_of_na": "| " + " | ".join(["N/A"] * 60) + " |",
    "long_table_na": TABLE_NA,
    "identical_short_rows": "| N/A | N/A |\n" * 120,
    "code_block_repeated_lines": "```asm\n" + "nop\n" * 150 + "```\n",
    "code_block_repeated_statement": "```c\n" + "    x = x + 1;\n" * 100 + "```\n",
    "spaces_only": " " * 3000,
    "empty": "",
}

LOOPS = {
    "three_chars": ("intro. ", "gfd" * 300),
    "single_char_500": ("intro. ", "a" * 500),
    "twenty_char_unit": ("intro. ", "abcdefghij0123456789" * 30),
    "multiline_unit": ("intro.\n", "ab\n" * 800),
}


@pytest.mark.parametrize("name", sorted(CLEAN))
def test_normal_markdown_never_trips_the_detector(cut, name):
    assert cut(CLEAN[name]) is None


@pytest.mark.parametrize("name", sorted(LOOPS))
def test_a_loop_is_found_at_its_start(cut, name):
    head, loop = LOOPS[name]
    pos = cut(head + loop)
    assert pos is not None and abs(pos - len(head)) <= 20, (name, pos)


def test_loop_below_the_span_threshold_is_ignored(cut):
    assert cut("x" + "gfd" * 160) is None  # 480 chars
    assert cut("x" + "ab\n" * 600) is None  # multiline units need 2000
    assert cut("x" + "gfd" * 167) is not None  # 501 chars


def test_unit_longer_than_20_chars_is_not_a_loop(cut):
    assert cut(("a" * 20 + "b") * 100) is None


def test_hard_cap_for_any_text_over_35000_chars(cut):
    text = " ".join(f"w{i}" for i in range(10000))
    assert len(text) > 35000 and cut(text) == 35000
    assert cut(text[:35000]) is None


def test_core_and_replay_copies_are_identical_text_and_behave_the_same():
    core = _core_snippet()
    core_part = core[core.index("_DEGEN_HARD_CAP = 35000"):].rstrip()
    src = REPLAY.read_text(encoding="utf-8")
    begin = src.index("# --- begin copy of core patch 13a ---\n") + len("# --- begin copy of core patch 13a ---\n")
    copy_part = src[begin:src.index("# --- end copy of core patch 13a ---")].rstrip()
    assert copy_part == core_part
    for text in [*CLEAN.values(), *(h + lp for h, lp in LOOPS.values())]:
        assert IMPLEMENTATIONS["core"](text) == IMPLEMENTATIONS["replay"](text)


def test_stream_tail_check_stops_within_a_couple_of_hundred_chars_of_the_threshold():
    text = "A useful start. " + "gfd" * 3000
    response, checked, found = "", 0, None
    for i in range(0, len(text), 40):  # small chunks
        response += text[i:i + 40]
        found, checked = rw.check_stream_tail(response, checked)
        if found is not None:
            break
    assert found is not None and abs(found - len("A useful start. ")) <= 20
    assert 500 <= len(response) - found <= 500 + rw.DEGEN_CHECK_STEP + 40  # aborted soon after the span reached 500


def test_stream_tail_check_ignores_normal_long_answers():
    response, checked = "", 0
    for i in range(0, len(TABLE_NA * 3), 50):
        response = (TABLE_NA * 3)[:i + 50]
        found, checked = rw.check_stream_tail(response, checked)
        assert found is None


# ---- replay logic (same decisions as the core) --------------------------------------------------------------------


def _attempts(*results):
    queue = list(results)
    seen = []

    def attempt(base_url, body, stream):
        seen.append(body)
        text, evals = queue.pop(0)
        return {"content": text, "thinking_chars": 0, "prompt_eval_count": 10, "eval_count": evals,
                "ollama_total_s": 1.0, "degenerate_at": IMPLEMENTATIONS["replay"](text)}

    return attempt, seen


GOOD = "# Report\n\n" + "\n".join(f"Paragraph {i} explains one more detail of the ring." for i in range(20))


def test_guard_clean_answer_is_one_call_no_retry():
    attempt, seen = _attempts((GOOD, 100))
    out = rw.generate_with_guard("u", {"think": True}, True, attempt=attempt)
    assert (out["degenerate"], out["retry"], out["retry_reason"]) == (False, False, None)
    assert out["content"] == GOOD and len(seen) == 1


def test_guard_degenerate_answer_is_cut_then_repeated_with_think_false():
    attempt, seen = _attempts((GOOD + "gfd" * 400, 700), ("fresh answer", 50))
    out = rw.generate_with_guard("u", {"think": True, "options": {"temperature": 0.35}}, True, attempt=attempt)
    assert (out["degenerate"], out["retry"], out["retry_reason"], out["retry_degenerate"]) == (True, True, "degenerate_loop", False)
    assert out["content"] == "fresh answer" and out["eval_count"] == 750 and out["first_eval_count"] == 700
    assert out["degenerate_excerpt"].startswith("gfdgfd")  # evidence of what was cut, kept in meta.json
    assert seen[1]["think"] is False and seen[1]["options"] == {"temperature": 0.35}  # same temperature


def test_guard_both_degenerate_keeps_the_longer_cleaned_text():
    attempt, _ = _attempts((GOOD + "gfd" * 400, 1), ("short. " + "gfd" * 400, 1))
    out = rw.generate_with_guard("u", {}, False, attempt=attempt)
    assert out["retry_degenerate"] and out["content"] == GOOD.rstrip()


def test_guard_no_retry_flag_cleans_and_flags_but_does_not_repeat():
    attempt, seen = _attempts((GOOD + "gfd" * 400, 1))
    out = rw.generate_with_guard("u", {}, True, retry=False, attempt=attempt)
    assert out["degenerate"] and not out["retry"] and out["content"] == GOOD.rstrip() and len(seen) == 1


def test_guard_empty_content_is_repeated_like_in_the_core():
    attempt, _ = _attempts(("  ", 5), ("now text", 7))
    out = rw.generate_with_guard("u", {}, False, attempt=attempt)
    assert (out["retry"], out["retry_reason"], out["content"], out["degenerate"]) == (True, "empty_content", "now text", False)


def test_summary_counts_degenerate_and_retries():
    def meta(i, deg, retry):
        return {"experiment": "E4", "run_id": "kgftsm7s", "variant": "v", "repeat": i, "think": "false", "prompt_chars": 1,
                "prompt_eval_count": 1, "eval_count": 1, "thinking_chars": 0, "duration_s": 1.0, "report_chars": 1,
                "truncated": False, "ungrounded": 0, "must_mention_pct": 1.0, "nc_patterns": 0, "off_topic_sections": 0,
                "degenerate": deg, "retry": retry}

    md = rw.render_summary("l", [meta(1, True, True), meta(2, False, False), meta(3, False, False)])
    assert "| вырожденных | 1 из 3 |" in md and "| повторов | 1 из 3 |" in md


# ---- reports of the earlier phases (local files, not in git) ------------------------------------------------------


LOOP_REPORTS = ["kgftsm7s__t025__k2", "okiaxwca__t025__k1", "okiaxwca__t025__k2"]


@pytest.mark.skipif(not (ROOT / "outputs" / "replay" / "wave1-temp").is_dir(), reason="outputs/replay is not mounted")
def test_repeated_lines_rule_fires_only_on_the_three_t025_loops_among_all_replay_reports():
    reports = sorted((ROOT / "outputs" / "replay").glob("*/*/report.md"))
    assert len(reports) >= 114
    by_rule2, by_any = [], []
    for report in reports:
        text = report.read_text(encoding="utf-8")
        if rw._repeated_lines_cut(text) is not None:
            by_rule2.append(report.parent.name)
        if rw.degenerate_cut(text) is not None:
            by_any.append(report.parent.name)
        assert (_core_ns["_repeated_lines_cut"](text) is None) == (rw._repeated_lines_cut(text) is None)
    assert sorted(by_rule2) == LOOP_REPORTS
    assert sorted(by_any) == sorted([*LOOP_REPORTS, "kgftsm7s__ph1__k2"])  # the short-unit loop of phase 1 stays caught


@pytest.mark.skipif(not (ROOT / "outputs" / "replay" / "wave1-temp").is_dir(), reason="outputs/replay is not mounted")
def test_t025_loops_are_cut_right_after_the_first_copy_of_the_block():
    for name in LOOP_REPORTS:
        text = (ROOT / "outputs" / "replay" / "wave1-temp" / name / "report.md").read_text(encoding="utf-8")
        pos = rw.degenerate_cut(text)
        assert pos is not None and pos < 20000
        kept = text[:pos].rstrip()
        assert rw.degenerate_cut(kept) is None
        assert kept.count("rte_ring_rts.h File Reference") + kept.count("File Reference") <= 40


# ---- R-1.2: repeated line blocks -------------------------------------------------------------------------------------

LINK_A = "*   DPDK: lib/ring/rte_ring_rts.h File Reference (https://doc.dpdk.org/api/rte__ring__rts_8h.html)"
LINK_B = "*   DPDK: lib/ring/rte_ring_rts.h File Reference (http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html)"


def _block_text(block, times, head="# Report\n\nIntro paragraph.\n\n"):
    return head + "\n".join(block * times) + "\n"


@pytest.mark.parametrize("block", [
    [LINK_A],
    [LINK_A, LINK_B],
    [LINK_A, LINK_B, "line three of a block that repeats", "line four of the same repeating block"],
    ["x" * 400, "y" * 400, "z" * 400, "w" * 400],  # 6 copies = 9600 chars: more than a 4000-char tail window
], ids=["1_line", "2_lines", "4_lines", "4_long_lines"])
def test_block_of_up_to_four_lines_repeated_six_times_is_cut_after_the_first_copy(cut, block_cut, block):
    head = "# Report\n\nIntro paragraph.\n\n"
    text = _block_text(block, 6, head)
    expected = len(head) + len("\n".join(block)) + 1  # start of the second copy; one copy stays
    assert block_cut(text) == expected
    assert cut(text) == expected
    assert cut(_block_text(block, 5, head)) is None  # five copies are still fine


def test_streamed_long_block_is_found_with_the_whole_answer_check():
    block = ["x" * 400, "y" * 400, "z" * 400, "w" * 400]
    text = _block_text(block, 8)
    response, checked, found = "", 0, None
    for i in range(0, len(text), 50):
        response += text[i:i + 50]
        found, checked = rw.check_stream_tail(response, checked)
        if found is not None:
            break
    assert found is not None and found < 4200
    assert len(response) < found + 6 * 1604 + rw.DEGEN_CHECK_STEP + 50  # stopped soon after the sixth copy


@pytest.mark.parametrize("name,text", [
    ("six_identical_na_rows", "| Parameter | A | B | C |\n|---|---|---|---|\n" + "| N/A | N/A | N/A |\n" * 6),
    ("ten_identical_lines_in_code", "Text.\n```c\n" + "    ring->prod.head = new_value_for_head;\n" * 10 + "```\n"),
    ("five_identical_link_lines", _block_text([LINK_A], 5)),
    ("five_copies_of_a_pair", _block_text([LINK_A, LINK_B], 5)),
    ("six_rules", "-----------------------------\n" * 6),
    ("six_short_lines", "ok\nok\nok\nok\nok\nok\nok\n"),
    ("alternating_different_lines", "\n".join(f"{LINK_A} {i}" for i in range(30))),
    ("unclosed_fence_with_repeats", "```text\n" + (LINK_A + "\n") * 9),
])
def test_repeated_lines_rule_ignores_legitimate_repeats(cut, block_cut, name, text):
    assert block_cut(text) is None, name
    assert cut(text) is None, name


def test_repeats_after_a_closed_code_block_are_still_found(block_cut):
    text = "```c\nint x;\n```\n" + (LINK_A + "\n") * 6
    assert block_cut(text) == text.index(LINK_A) + len(LINK_A) + 1
