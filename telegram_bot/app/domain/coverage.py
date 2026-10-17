"""MP-31: aspects of a topic and the `## Coverage` table of a report.

Aspects are parsed from the topic text without a model. The topic is cut at its first colon (`<component>: a, b and c`; without a colon the
whole text is used), the rest is split into items:
  - at `;` and at ` / ` (a slash with spaces on both sides; `CR1/CR2` and `single/multi` stay whole);
  - at `,`; when there are commas, only the last item may be split at ` and ` / ` и ` (`submission and completion queue ring buffers, zero-copy
    mechanisms` keeps its first `and`); without commas every ` and ` / ` и ` is a separator.
Items are trimmed, whitespace is collapsed, a leading `and` / `or` is dropped, items with no letter are dropped, duplicates (case-insensitive)
are dropped, at most MAX_ASPECTS stay. With fewer than 2 aspects the caller asks a model (services/aspects.py).

The table check (`check_coverage`): the section `## Coverage` is found by its heading; each aspect is matched to a table row by words
(lower case, no punctuation, stop words dropped, plural `s` cut): a row matches an aspect when at least 60 % of the aspect's words are in
the row's first cell and at least 40 % of the cell's words are in the aspect (or one word set contains the other); one row serves one
aspect, the best score first. Aspects without a row are appended as `| <aspect> (added by validator) | not in sources | — |`; rows
that match no aspect stay.  coverage_pct = (covered + 0.5 * partial) / number of aspects.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

MAX_ASPECTS = 8
STOP = {"and", "or", "of", "the", "a", "an", "for", "in", "on", "to", "with", "by"}
_HEADING = re.compile(r"(?mi)^(#{1,6})[ \t]+Coverage[ \t]*#*[ \t]*$")
_ANY_HEADING = re.compile(r"(?m)^#{1,6}[ \t]+\S")
_CONCLUSION = re.compile(r"(?mi)^#{1,6}[ \t]+Conclusion\b")
_STATUS_NOT = re.compile(r"not\s+in\s+sources|not\s+covered|missing|absent|no\s+data|not\s+found", re.I)
VALIDATOR_NOTE = "(added by validator)"


def _split_items(rest: str) -> List[str]:
    out: List[str] = []
    for chunk in re.split(r";|\s+/\s+", rest):
        parts = [p.strip() for p in chunk.split(",") if p.strip()]
        if not parts:
            continue
        if len(parts) > 1:
            last = re.split(r"\s+(?:and|и)\s+", parts[-1], maxsplit=1)
            parts = parts[:-1] + [p.strip() for p in last if p.strip()]
        else:
            parts = [p.strip() for p in re.split(r"\s+(?:and|и)\s+", parts[0]) if p.strip()]
        out.extend(parts)
    return out


def parse_topic_aspects(topic: str, max_aspects: int = MAX_ASPECTS) -> List[str]:
    """Aspects of a topic text, deterministic (see the module docstring); [] for an empty text."""
    text = " ".join((topic or "").split())
    if not text:
        return []
    rest = text.split(":", 1)[1] if ":" in text else text
    aspects: List[str] = []
    seen = set()
    for item in _split_items(rest):
        item = re.sub(r"^(?:and|or)\s+", "", " ".join(item.split()), flags=re.I).strip(" .;:")
        if not re.search(r"[A-Za-z0-9Ѐ-ӿ]", item):
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        aspects.append(item)
        if len(aspects) >= max_aspects:
            break
    return aspects


# ---- the table ---------------------------------------------------------------------------------------------------------------


def _words(text: str) -> set:
    out = set()
    for w in re.findall(r"[a-z0-9Ѐ-ӿ]+", text.lower()):
        if w in STOP:
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") else w)
    return out


def _match_score(aspect: str, cell: str) -> float:
    a, c = _words(aspect), _words(cell)
    if not a or not c:
        return 0.0
    inter = len(a & c)
    if (a <= c or c <= a) and (min(len(a), len(c)) >= 2 or a == c):  # one word inside a long phrase is too little
        return 1.0
    if inter / len(a) >= 0.6 and inter / len(c) >= 0.4:
        return inter / len(a)
    return 0.0


def _status(cell: str) -> str:
    low = cell.lower()
    if re.search(r"partial", low):
        return "partial"
    if _STATUS_NOT.search(low):
        return "not in sources"
    if re.search(r"covered|full|yes", low):
        return "covered"
    return "unknown"


def find_section(report: str) -> Optional[Tuple[int, int]]:
    """(start, end) character range of the `## Coverage` section: from its heading to the next heading (or the end)."""
    m = _HEADING.search(report)
    if not m:
        return None
    nxt = _ANY_HEADING.search(report, m.end())
    return m.start(), (nxt.start() if nxt else len(report))


def strip_coverage(report: str) -> str:
    """The report without its Coverage section (the fact check does not read it: aspect names are not claims)."""
    span = find_section(report)
    return report if span is None else report[:span[0]] + report[span[1]:]


def _rows(section: str) -> List[Tuple[int, List[str]]]:
    """[(line index, cells)] of the data rows of the first table of the section."""
    lines = section.split("\n")
    rows: List[Tuple[int, List[str]]] = []
    seen_header = False
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s.startswith("|"):
            if rows or seen_header:
                break
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            seen_header = True
            continue
        if not seen_header:  # the header row
            seen_header = True
            continue
        rows.append((i, cells))
    return rows


def check_coverage(report: str, aspects: List[str]) -> Tuple[str, Dict[str, Any]]:
    """(report with the missing aspects appended, info). info: has_section, position, matched {aspect: status}, added [aspect],
    extra [row names], unknown_status [aspect], coverage_pct (None without aspects)."""
    info: Dict[str, Any] = {"has_section": False, "position": None, "matched": {}, "added": [], "extra": [], "unknown_status": [], "coverage_pct": None}
    if not aspects:
        return report, info
    span = find_section(report)
    if span is None:
        info["coverage_pct"] = 0.0
        return report, info
    info["has_section"] = True
    concl = _CONCLUSION.search(report)
    info["position"] = "no_conclusion" if concl is None else ("before_conclusion" if span[0] < concl.start() else "after_conclusion")
    section = report[span[0]:span[1]]
    rows = _rows(section)
    candidates = []
    for ai, a in enumerate(aspects):
        for ri, (_, cells) in enumerate(rows):
            sc = _match_score(a, cells[0] if cells else "")
            if sc > 0:
                candidates.append((sc, ai, ri))
    used_a, used_r = set(), set()
    for sc, ai, ri in sorted(candidates, key=lambda t: (-t[0], t[1], t[2])):
        if ai in used_a or ri in used_r:
            continue
        used_a.add(ai)
        used_r.add(ri)
        cells = rows[ri][1]
        st = _status(cells[1] if len(cells) > 1 else "")
        info["matched"][aspects[ai]] = st
        if st == "unknown":
            info["unknown_status"].append(aspects[ai])
    info["extra"] = [rows[ri][1][0] for ri in range(len(rows)) if ri not in used_r and rows[ri][1]]
    missing = [a for i, a in enumerate(aspects) if i not in used_a]
    if missing:
        new_rows = [f"| {a} {VALIDATOR_NOTE} | not in sources | — |" for a in missing]
        lines = section.rstrip("\n").split("\n")
        if rows:
            at = rows[-1][0] + 1
            lines[at:at] = new_rows
        else:  # a section without a table: make one
            lines += ["", "| Aspect | Status | Sources |", "|---|---|---|"] + new_rows
        tail = "\n" * (len(section) - len(section.rstrip("\n")) or 1)
        report = report[:span[0]] + "\n".join(lines) + tail + report[span[1]:]
        for a in missing:
            info["matched"][a] = "not in sources"
        info["added"] = missing
    score = sum(1.0 if s == "covered" else 0.5 if s == "partial" else 0.0 for s in info["matched"].values())
    info["coverage_pct"] = round(100 * score / len(aspects), 1)
    return report, info


def move_coverage_before_conclusion(report: str) -> Tuple[str, Dict[str, Any]]:
    """R-4.1: a `## Coverage` section that stands after `## Conclusion` is moved to stand right before it (the text of the section is kept).
    Returns (report, {before, after, moved}); position is before_conclusion / after_conclusion / no_conclusion / no_section."""
    span = find_section(report)
    concl = _CONCLUSION.search(report)
    if span is None:
        return report, {"before": "no_section", "after": "no_section", "moved": False}
    pos = "no_conclusion" if concl is None else ("before_conclusion" if span[0] < concl.start() else "after_conclusion")
    if pos != "after_conclusion" or concl is None:
        return report, {"before": pos, "after": pos, "moved": False}
    section = report[span[0]:span[1]].rstrip("\n") + "\n\n"
    rest = report[:span[0]] + report[span[1]:]
    c2 = _CONCLUSION.search(rest)
    assert c2 is not None
    rest = rest.rstrip("\n") + "\n" if not rest.endswith("\n") else rest
    moved = rest[:c2.start()] + section + rest[c2.start():]
    return moved, {"before": pos, "after": "before_conclusion", "moved": True}


def status_from_count(n: int) -> str:
    """MP-30: the status the bot gives an aspect by the fact sheet: >= 2 facts covered, 1 partial, none not in sources."""
    return "covered" if n >= 2 else "partial" if n == 1 else "not in sources"


def apply_fact_status(report: str, aspects: List[str], facts: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, str]], Dict[str, str]]:
    """Rewrites the Status column of the Coverage table by the facts of the sheet (an aspect's facts are those whose `aspect` matches it by words).
    Returns (report, overridden [{aspect, model, sheet}], final statuses by aspect). Without a section or a table nothing changes."""
    span = find_section(report)
    final: Dict[str, str] = {}
    if span is None:
        return report, [], final
    section = report[span[0]:span[1]]
    rows = _rows(section)
    lines = section.split("\n")
    overridden: List[Dict[str, str]] = []
    used_r = set()
    for a in aspects:
        n = sum(1 for f in facts if _match_score(a, str(f.get("aspect", ""))) > 0)
        want = status_from_count(n)
        best = None
        for ri, (_, cells) in enumerate(rows):
            sc = _match_score(a, cells[0] if cells else "")
            if sc > 0 and ri not in used_r and (best is None or sc > best[0]):
                best = (sc, ri)
        final[a] = want
        if best is None:
            continue
        used_r.add(best[1])
        li, cells = rows[best[1]]
        cur = _status(cells[1] if len(cells) > 1 else "")
        if cur != want:
            overridden.append({"aspect": a, "model": cur, "sheet": want})
            new_cells = list(cells) + [""] * (3 - len(cells))
            new_cells[1] = want
            lines[li] = "| " + " | ".join(new_cells) + " |"
    if not overridden:
        return report, [], final
    return report[:span[0]] + "\n".join(lines) + report[span[1]:], overridden, final


def pct_from_statuses(statuses: Dict[str, str], n_aspects: int) -> Optional[float]:
    if not n_aspects:
        return None
    score = sum(1.0 if s == "covered" else 0.5 if s == "partial" else 0.0 for s in statuses.values())
    return round(100 * score / n_aspects, 1)
