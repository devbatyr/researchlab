"""MP-43: the consistency of two runs of the same topic and settings (`--repeat-of`): a diff of their fact sheets (facts.json).

Facts are matched inside one aspect (the aspect, normalised, must be equal). Within an aspect the claims are compared after normalisation
(NFKC, lower case, every run of non-letter / non-digit characters becomes one space, `_` is kept); two claims match when the similarity of
the normalised texts (difflib ratio) is at least THRESHOLD (0.8). Matching is greedy and one to one: the best pairs first.

Discrepancies:
  - value: a matched pair whose values differ (both non-empty, compared without spaces and case);
  - only_first / only_second: a fact of one run that has no match in the other.
A matched pair with equal values (or empty values) is an agreement and is only counted.

The result: {"counts": {...}, "items": [...]} with at most MAX_ITEMS items (the first ones in the order of the first run).
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

THRESHOLD = 0.8
MAX_ITEMS = 20
MESSAGE_LINES = 10
_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)


def normalize_text(text: Any) -> str:
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    return " ".join(_NON_WORD.sub(" ", t).split())


def normalize_value(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")).lower())


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, normalize_text(a), normalize_text(b)).ratio()


def facts_of(sheets: Any) -> List[Dict[str, Any]]:
    """The facts of a facts.json (`{"sheets": [{"facts": [...]}]}`), in order; a file without sheets gives []."""
    out: List[Dict[str, Any]] = []
    if isinstance(sheets, Mapping):
        sheets = sheets.get("sheets")
    for sheet in sheets or []:
        for f in (sheet.get("facts") or []) if isinstance(sheet, Mapping) else []:
            if isinstance(f, Mapping) and normalize_text(f.get("claim")):
                out.append(dict(f))
    return out


def _item(kind: str, aspect: str, claim: str, value_a: str = "", value_b: str = "", score: Optional[float] = None) -> Dict[str, Any]:
    item: Dict[str, Any] = {"kind": kind, "aspect": aspect, "claim": claim}
    if kind == "value":
        item.update(value_a=value_a, value_b=value_b)
    if score is not None:
        item["similarity"] = round(score, 3)
    return item


def compare(first: Sequence[Mapping[str, Any]], second: Sequence[Mapping[str, Any]], threshold: float = THRESHOLD) -> Dict[str, Any]:
    """The diff of two lists of facts (see the module docstring)."""
    used_second: set = set()
    candidates: List[Tuple[float, int, int]] = []
    for i, fa in enumerate(first):
        for j, fb in enumerate(second):
            if normalize_text(fa.get("aspect")) != normalize_text(fb.get("aspect")):
                continue
            score = similarity(str(fa.get("claim") or ""), str(fb.get("claim") or ""))
            if score >= threshold:
                candidates.append((score, i, j))
    candidates.sort(key=lambda t: (-t[0], t[1], t[2]))
    pair_of: Dict[int, Tuple[int, float]] = {}
    for score, i, j in candidates:
        if i in pair_of or j in used_second:
            continue
        pair_of[i] = (j, score)
        used_second.add(j)

    counts = {"first": len(first), "second": len(second), "pairs": len(pair_of), "agree": 0, "value_mismatch": 0, "only_first": 0, "only_second": 0}
    items: List[Dict[str, Any]] = []
    for i, fa in enumerate(first):
        aspect, claim = str(fa.get("aspect") or ""), str(fa.get("claim") or "")
        if i not in pair_of:
            counts["only_first"] += 1
            items.append(_item("only_first", aspect, claim))
            continue
        j, score = pair_of[i]
        fb = second[j]
        va, vb = normalize_value(fa.get("value")), normalize_value(fb.get("value"))
        if va and vb and va != vb:
            counts["value_mismatch"] += 1
            items.append(_item("value", aspect, claim, str(fa.get("value")), str(fb.get("value")), score))
        else:
            counts["agree"] += 1
    for j, fb in enumerate(second):
        if j not in used_second:
            counts["only_second"] += 1
            items.append(_item("only_second", str(fb.get("aspect") or ""), str(fb.get("claim") or "")))
    return {"counts": counts, "items": items[:MAX_ITEMS]}


def message_lines(result: Mapping[str, Any], limit: int = MESSAGE_LINES) -> List[str]:
    """The discrepancies for the message after the second run (at most `limit` lines, plain text)."""
    counts = result.get("counts") or {}
    head = (f"🔁 Второй прогон: совпало {counts.get('agree', 0)}, разное значение {counts.get('value_mismatch', 0)}, "
            f"только в первом {counts.get('only_first', 0)}, только во втором {counts.get('only_second', 0)} "
            f"(пар {counts.get('pairs', 0)}, порог {THRESHOLD})")
    lines = [head]
    for item in result.get("items") or []:
        if len(lines) >= limit:
            break
        if item.get("kind") == "value":
            lines.append(f"• значение: {item.get('aspect')}: «{item.get('claim')}» — {item.get('value_a')} / {item.get('value_b')}")
        elif item.get("kind") == "only_first":
            lines.append(f"• только в первом: {item.get('aspect')}: «{item.get('claim')}»")
        elif item.get("kind") == "only_second":
            lines.append(f"• только во втором: {item.get('aspect')}: «{item.get('claim')}»")
    return lines[:limit]


def load_facts(path: str) -> Optional[List[Dict[str, Any]]]:
    """The facts of a facts.json file; None when there is no such file (the run wrote no fact sheet)."""
    import json
    import os

    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return facts_of(json.load(f))


def find_facts_dir(outputs_dir: str, run_id: str) -> Optional[str]:
    """The folder of a run in outputs/<date>/<time>_<topic>_<run_id>/ (the run's id is the end of the folder name)."""
    import glob
    import os

    for path in sorted(glob.glob(os.path.join(outputs_dir, "*", f"*_{run_id}"))):
        if os.path.isdir(path):
            return path
    return None


def compare_runs(outputs_dir: str, first_run_id: str, second_dir: str) -> Dict[str, Any]:
    """The quality block of a repeated run: the counts and the first items, against the first run's folder. Never raises."""
    import os

    try:
        first_dir = find_facts_dir(outputs_dir, first_run_id)
        first = load_facts(os.path.join(first_dir, "facts.json")) if first_dir else None
        second = load_facts(os.path.join(second_dir, "facts.json"))
        if first is None or second is None:
            return {"repeat_of": first_run_id, "error": "no facts.json in one of the runs"}
        result = compare(first, second)
        return {"repeat_of": first_run_id, "threshold": THRESHOLD, **result}
    except Exception as e:  # the comparison never fails the run
        return {"repeat_of": first_run_id, "error": f"{type(e).__name__}: {e}"[:200]}
