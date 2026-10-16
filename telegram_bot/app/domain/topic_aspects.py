"""MP-13: aspects of a topic and short pinned queries, parsed deterministically from the topic text.

A topic written as `<component>: a, b and c` gives the queries `<component tokens> a`, `<component tokens> b`, ... (up to 4).
The component tokens are the words of the part before the colon that look like names (a capital letter, a digit or an
underscore: `DPDK rte_ring`, `Linux io_uring`, `Raft`, `STM32 SPI`, `PostgreSQL WAL`); the lower-case words of the description
(`ring buffer architecture`) are left out so that a query stays short. Without a colon there are no aspects. Only ASCII text
is used (the sub-queries of the lab are English).
"""

from __future__ import annotations

import re
from typing import List

MAX_ASPECTS = 4
MAX_COMPONENT_TOKENS = 4
MAX_ASPECT_WORDS = 6
_TOKEN_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./+-]*")
_NAMELIKE_RE = re.compile(r"[A-Z0-9_]")


def component_tokens(text: str, limit: int = MAX_COMPONENT_TOKENS) -> List[str]:
    """Name-like words (capital, digit or underscore) of `text`, in order, without repeats; the first words when there are none."""
    words = [w.strip(".,;:()") for w in _TOKEN_RE.findall(text or "")]
    words = [w for w in words if len(w) >= 2 and not w.isdigit()]
    names = [w for w in words if _NAMELIKE_RE.search(w)]
    chosen = names or words[:3]
    out: List[str] = []
    for w in chosen:
        if w not in out:
            out.append(w)
    return out[:limit]


def _split_items(rest: str) -> List[str]:
    """`a, b and c` -> [a, b, c]; `a and b` -> [a, b]; the `and` inside a single comma item is kept (`submission and completion queue`)."""
    parts = [p.strip() for p in rest.split(",") if p.strip()]
    if not parts:
        return []
    last = parts[-1]
    if len(parts) > 1:  # `x, y and z`: only the last item may carry the `and`
        pieces = re.split(r"\s+and\s+", last, maxsplit=1)
    else:  # `x and y`
        pieces = re.split(r"\s+and\s+", last)
    return parts[:-1] + [p.strip() for p in pieces if p.strip()]


def parse_aspects(topic: str, max_aspects: int = MAX_ASPECTS) -> List[str]:
    """Aspect queries of a `<component>: a, b and c` topic; [] without a colon or for non-ASCII text."""
    if not topic or ":" not in topic or not topic.isascii():
        return []
    head, rest = topic.split(":", 1)
    tokens = component_tokens(head)
    if not tokens:
        return []
    component = " ".join(tokens)
    queries: List[str] = []
    for item in _split_items(rest):
        words = item.split()
        if not words:
            continue
        q = f"{component} {' '.join(words[:MAX_ASPECT_WORDS])}"
        if q not in queries:
            queries.append(q)
        if len(queries) >= max_aspects:
            break
    return queries


def hardware_pinned(topic: str) -> List[str]:
    """One short pinned query for the hardware profile: the component tokens and `reference manual` (<= 6 words)."""
    if not topic:
        return []
    head = topic.split(":", 1)[0]  # Latin tokens only: a Russian topic with STM32 / SPI in it still gives `STM32 SPI reference manual`
    tokens = component_tokens(head)
    if not tokens:
        return []
    return [" ".join(tokens[:4] + ["reference", "manual"])]
