"""MP-31 (core 0.3.25): the coverage rule in the writer prompt and patch 25."""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "scripts" / "core_ext"
sys.path.insert(0, str(EXT))
spec = importlib.util.spec_from_file_location("researchlab_context", EXT / "researchlab_context.py")
assert spec and spec.loader
rc = importlib.util.module_from_spec(spec)
sys.modules["researchlab_context"] = rc
spec.loader.exec_module(rc)


def test_rule_lists_every_aspect_once_in_order_and_names_the_table():
    rule = rc.coverage_rule(["log replication", "leader election", "split-brain safety guarantees"])
    assert 'Before the section "## Conclusion" write a section "## Coverage"' in rule
    assert "Aspect | Status | Sources" in rule and "covered" in rule and "partial" in rule and "not in sources" in rule
    assert rule.index("1. log replication") < rule.index("2. leader election") < rule.index("3. split-brain safety guarantees")
    assert rule.count("log replication") == 1 and "add no facts" in rule


def test_conclusion_variant_starts_with_the_table():
    rule = rc.coverage_rule(["a1", "a2"], conclusion=True)
    assert rule.startswith('Coverage of the topic. Start your answer with a section "## Coverage"') and 'after it' in rule


def test_fewer_than_two_aspects_or_a_bad_value_gives_no_rule():
    for bad in (None, [], ["only one"], "text", ["", "  "], [1, 2]):
        assert rc.coverage_rule(bad) == ""


def _patches():
    tree = ast.parse((ROOT / "scripts" / "patch_server_utils.py").read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "apply":
            a = node.value.args
            if len(a) >= 4 and all(isinstance(x, ast.Constant) for x in a[1:4]):
                out[a[1].value] = (a[2].value, a[3].value)
    return out


def test_patch_25_replacements_keep_their_anchor_and_add_the_rule():
    p = _patches()
    for pid in ("patch_25a_coverage_rule_report", "patch_25b_coverage_rule_conclusion_var", "patch_25c_coverage_rule_conclusion_prompt",
                "patch_25d_aspects_branch", "patch_25e_aspects_to_handler"):
        old, new = p[pid]
        assert old.strip() in new or pid == "patch_25c_coverage_rule_conclusion_prompt", pid
    assert "_coverage_rule(headers.get(\"aspects\")" in p["patch_25a_coverage_rule_report"][1]
    assert "conclusion=True" in p["patch_25b_coverage_rule_conclusion_var"][1] and "+ ((\"\\n\\n\" + _cov) if _cov else \"\")" in p["patch_25c_coverage_rule_conclusion_prompt"][1]
    assert "log_data['content']['aspects']" in p["patch_25d_aspects_branch"][1]
    assert "send_json({\"aspects\"" in p["patch_25e_aspects_to_handler"][1]
