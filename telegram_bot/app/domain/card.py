"""MP-51: the report card - one Telegram message instead of the paragraph of the Conclusion.

The card is built from the saved report (its YAML head and its sections): the key findings (first items of `## Conclusion`, without the
[n] markers), the aspects with status `not in sources` (`## Coverage`) and the lines «Not stated» of the gaps (at most 5), the coverage
(covered / partial / not in sources), the cited sources by tier (primary / secondary / community, the tier from the profile's domains), the
stale and weak sources (MP-42), the judge's count (`—` when the judge is off), the library version (B6-2) and the duration.

A missing section (no Conclusion, no Coverage, no References) is shown as «—», never an error. Two renderings of the same data: HTML for
Telegram (every text value is escaped) and plain text (the fallback when Telegram refuses the markup). A card is at most CARD_MAX
characters; it aims at CARD_TARGET.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .source_meta import tier as source_tier

CARD_MAX = 4096  # Telegram's limit for one message
CARD_TARGET = 3500
MAX_FINDINGS = 5
MAX_NOT_STATED = 5
CITE = re.compile(r"\[(\d+)\]")
MARKERS = re.compile(r"⚠️?\s*\[[^\]]*\]|\[[^\]]*\]|\*\*|`")
LIST_ITEM = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.*)$")


@dataclass
class Card:
    query: str = ""
    profile: str = ""
    duration_s: Optional[int] = None
    findings: List[str] = field(default_factory=list)
    has_conclusion: bool = False
    not_in_sources: List[str] = field(default_factory=list)
    not_stated: List[str] = field(default_factory=list)
    has_coverage: bool = False
    covered: int = 0
    partial: int = 0
    not_count: int = 0
    tiers: Optional[Tuple[int, int, int]] = None  # primary, secondary, community (cited sources); None without References
    stale: List[int] = field(default_factory=list)
    weak: List[int] = field(default_factory=list)
    judge_unsupported: Optional[int] = None
    library: Optional[str] = None


def parse_frontmatter(report_md: str) -> Dict[str, Any]:
    """Top-level scalars and the `quality:` block of the YAML head written by format_yaml_metadata (values are JSON)."""
    out: Dict[str, Any] = {"quality": {}}
    text = (report_md or "").lstrip()
    if not text.startswith("---"):
        return out
    end = text.find("\n---", 3)
    if end == -1:
        return out
    block = text[3:end].splitlines()
    in_quality = False
    for line in block:
        if not line.strip():
            continue
        if not line.startswith(" "):
            in_quality = line.strip() == "quality:"
            key, _, value = line.partition(":")
            if not in_quality and value.strip():
                out[key.strip()] = _load(value.strip())
        elif in_quality and ":" in line:
            key, _, value = line.strip().partition(":")
            out["quality"][key.strip()] = _load(value.strip())
    return out


def _load(value: str) -> Any:
    try:
        return json.loads(value)
    except ValueError:
        return value.strip('"')


def _body(report_md: str) -> str:
    text = (report_md or "").lstrip()
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4:].lstrip("\n")
    return text


def _sections(body: str) -> Dict[str, str]:
    """{lower-case title: text} of the `## ` sections; a title is cut at the first `#`/`##` of the same or upper level."""
    out: Dict[str, str] = {}
    current: Optional[str] = None
    lines: List[str] = []
    for line in body.split("\n"):
        m = re.match(r"^##\s+(.*?)\s*$", line)
        if m and not line.startswith("###"):
            if current is not None:
                out.setdefault(current, "\n".join(lines).strip())
            current, lines = m.group(1).strip().lower(), []
        elif current is not None:
            lines.append(line)
    if current is not None:
        out.setdefault(current, "\n".join(lines).strip())
    return out


def _find(sections: Dict[str, str], *keys: str) -> Optional[str]:
    for title, text in sections.items():
        if any(title == k or title.startswith(k) for k in keys):
            return text
    return None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", MARKERS.sub("", text)).strip(" .;:")


def _findings(conclusion: Optional[str]) -> List[str]:
    """The first items of the Conclusion (a list), or its first sentences (prose); no [n] tails."""
    if not conclusion:
        return []
    items = [m.group(1) for line in conclusion.split("\n") if (m := LIST_ITEM.match(line))]
    if not items:
        items = [p for p in re.split(r"(?<=[.!?])\s+", " ".join(conclusion.split())) if len(p) > 20][:MAX_FINDINGS]
    out = []
    for item in items:
        c = _clean(item)
        if c:
            out.append(c[:300])
        if len(out) == MAX_FINDINGS:
            break
    return out


def _coverage(text: Optional[str]) -> Tuple[bool, List[str], int, int, int]:
    """(has the table, the aspects not in sources, covered, partial, not in sources) from `| Aspect | Status | Sources |` rows."""
    if text is None:
        return False, [], 0, 0, 0
    rows = [ln for ln in text.split("\n") if ln.strip().startswith("|")]
    body = [r for r in rows[2:]] if len(rows) > 2 and set(rows[1].replace("|", "").strip()) <= set("-: ") else []
    not_in: List[str] = []
    covered = partial = missing = 0
    for row in body:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        status = cells[1].lower()
        if status == "covered":
            covered += 1
        elif status == "partial":
            partial += 1
        elif status.startswith("not"):
            missing += 1
            not_in.append(_clean(cells[0]))
    return True, not_in, covered, partial, missing


def _not_stated(gaps: Optional[str]) -> List[str]:
    if not gaps:
        return []
    out = []
    for line in gaps.split("\n"):
        m = LIST_ITEM.match(line)
        text = m.group(1) if m else ""
        if text and "not stated" in text.lower():
            out.append(_clean(text)[:240])
        if len(out) == MAX_NOT_STATED:
            break
    return out


def _references(text: Optional[str]) -> Dict[int, str]:
    out: Dict[int, str] = {}
    for line in (text or "").split("\n"):
        m = re.match(r"^\s*(?:[-*]\s*)?\[(\d+)\]\s+(\S+)", line)
        if m:
            out[int(m.group(1))] = m.group(2)
    return out


def _cited(body: str) -> List[int]:
    """The numbers cited in the text (before `## References`), in first-use order."""
    text = body.split("\n## References", 1)[0]
    seen: List[int] = []
    for m in CITE.finditer(text):
        n = int(m.group(1))
        if n not in seen:
            seen.append(n)
    return seen


def build_card(report_md: str) -> Card:
    fm = parse_frontmatter(report_md)
    quality = fm.get("quality") or {}
    body = _body(report_md)
    sections = _sections(body)
    card = Card(query=str(fm.get("query") or ""), profile=str(fm.get("profile") or ""))
    if isinstance(fm.get("duration_seconds"), (int, float)):
        card.duration_s = int(fm["duration_seconds"])

    conclusion = _find(sections, "conclusion")
    card.has_conclusion = conclusion is not None
    card.findings = _findings(conclusion)

    coverage = _find(sections, "coverage")
    card.has_coverage, card.not_in_sources, card.covered, card.partial, card.not_count = _coverage(coverage)

    card.not_stated = _not_stated(_find(sections, "gaps"))

    refs = _references(_find(sections, "references"))
    if refs:
        from ..domain.profiles import get_profile  # the tier is the profile's view of the domains

        try:
            profile = get_profile(card.profile or "systems")
        except Exception:
            profile = {}
        counts = [0, 0, 0]
        for n in _cited(body):
            if n in refs:
                t = source_tier(refs[n], profile)
                if t == "primary":
                    counts[0] += 1
                elif t == "secondary":
                    counts[1] += 1
                elif t in ("community", "deny"):
                    counts[2] += 1
        card.tiers = (counts[0], counts[1], counts[2])

    card.stale = [int(s["n"]) for s in (quality.get("stale_sources") or []) if isinstance(s, dict) and isinstance(s.get("n"), int)]
    card.weak = [int(s["n"]) for s in (quality.get("weak_sources") or []) if isinstance(s, dict) and isinstance(s.get("n"), int)]
    judge = quality.get("judge_unsupported")
    card.judge_unsupported = judge if isinstance(judge, int) else None
    lib = quality.get("library")
    if isinstance(lib, dict) and lib.get("version"):
        card.library = str(lib["version"])
    return card


# ---- rendering -----------------------------------------------------------------------------------------------------------------------------------


def _duration(seconds: Optional[int]) -> str:
    if seconds is None:
        return "—"
    m, s = divmod(int(seconds), 60)
    return f"{m} мин {s} с" if m else f"{s} с"


def _lines(card: Card, esc) -> List[str]:
    """The card as lines: every value goes through `esc` (HTML escaping, or identity for plain text)."""
    b = (lambda t: f"<b>{t}</b>") if esc is html.escape else (lambda t: t)
    out = [b("📋 Карточка отчёта")]
    if card.query:
        out.append(f"📌 {esc(card.query)}")
    meta = []
    if card.profile:
        meta.append(f"🎯 {esc(card.profile)}")
    meta.append(f"⏱ {_duration(card.duration_s)}")
    out.append(" · ".join(meta))
    if card.library:
        out.append(f"📚 Library: {esc(card.library)}")
    out.append("")
    out.append(b("Выводы"))
    if card.findings:
        out.extend(f"{i}. {esc(f)}" for i, f in enumerate(card.findings, 1))
    else:
        out.append("— (раздела Conclusion нет)")
    out.append("")
    out.append(f"{b('Not in sources')}: " + (", ".join(esc(a) for a in card.not_in_sources) if card.not_in_sources else "—"))
    if card.not_stated:
        out.append(b("Not stated"))
        out.extend(f"• {esc(g)}" for g in card.not_stated)
    if card.has_coverage:
        out.append(f"{b('Покрытие аспектов')}: covered / partial / not: {card.covered} / {card.partial} / {card.not_count}")
    else:
        out.append(f"{b('Покрытие аспектов')}: — (раздела Coverage нет)")
    if card.tiers is not None:
        p, s, c = card.tiers
        out.append(f"{b('Источники')} (процитированные) primary / secondary / community: {p} / {s} / {c}")
    else:
        out.append(f"{b('Источники')}: — (раздела References нет)")
    if card.stale:
        out.append(f"{b('Устаревшие')}: " + ", ".join(f"[{n}]" for n in card.stale))
    if card.weak:
        out.append(f"{b('Слабые')}: " + ", ".join(f"[{n}]" for n in card.weak))
    judge = f"unsupported: {card.judge_unsupported}" if card.judge_unsupported is not None else "—"
    out.append(f"{b('Судья')}: {judge}")
    return out


def _fit(card: Card, esc) -> str:
    """The card at most CARD_TARGET characters when the findings are long: the findings are cut first, then the not-stated lines."""
    text = "\n".join(_lines(card, esc))
    trimmed = card
    while len(text) > CARD_TARGET and trimmed.findings:
        trimmed = Card(**{**trimmed.__dict__, "findings": [f[:max(60, len(f) - 80)] for f in trimmed.findings]})
        text = "\n".join(_lines(trimmed, esc))
        if all(len(f) <= 60 for f in trimmed.findings):
            break
    while len(text) > CARD_TARGET and trimmed.not_stated:
        trimmed = Card(**{**trimmed.__dict__, "not_stated": trimmed.not_stated[:-1]})
        text = "\n".join(_lines(trimmed, esc))
    return text[:CARD_MAX]


def render_html(card: Card) -> str:
    """The card for Telegram (parse_mode HTML): every value escaped."""
    return _fit(card, html.escape)


def render_plain(card: Card) -> str:
    """The same card without markup (the fallback when Telegram refuses the HTML)."""
    return _fit(card, lambda t: str(t))
