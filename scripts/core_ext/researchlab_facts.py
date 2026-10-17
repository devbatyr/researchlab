"""MP-30: the fact sheet. Call 1 extracts atomic facts from the numbered sources, then the writer (call 2) gets the sheet next to the context.

  - call 1: SMART model, T = 0.1, think from OLLAMA_THINK (false), JSON `{"facts": [...]}`, output limited by `num_predict`;
    input: the numbered context (`[n] Source: ...` blocks, as the writer sees it) and the aspects of the topic;
  - every fact is `{aspect, claim, value, unit, source: n, quote}`; the quote must be a substring of the text of source n after the
    normalisation (NFKC, one space for any run of white space, straight quotes and dashes); a fact that fails is dropped and counted by
    reason: `no_source` (source n is not in the context), `empty_quote`, `no_quote_match`; at most FACT_SHEET_MAX facts stay;
  - the writer rule (`writer_block`) lists the verified facts; the sheet is shortened to fit the prompt budget, never the context:
    first the quotes go out of the listing, then facts from the end (the aspects come in the order of the list).
Pure functions plus one coroutine (`run_fact_sheet`); the coroutine's LLM call goes through the core's `create_chat_completion`, so it is
traced as kind `fact_sheet` in `content.llm_calls`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from .researchlab_context import HEADER_RE
except ImportError:  # pragma: no cover - exercised by the tests
    from researchlab_context import HEADER_RE

MAX_QUOTE = 200
NUM_PREDICT = 5000
DEFAULT_MAX_FACTS = 60

SYSTEM_PROMPT = (
    "You extract facts from numbered sources for a technical report. Use ONLY the text of the sources below; never your own knowledge. "
    "Return a JSON object {\"facts\": [...]}. Each fact is {\"aspect\": <one of the given aspects, copied exactly>, \"claim\": <one short "
    "sentence>, \"value\": <number, identifier, register bit, version or limit the fact states, or \"\" when the fact is a mechanism>, "
    "\"unit\": <unit of the value or \"\">, \"source\": <the number n of the source>, \"quote\": <a passage copied word for word from "
    "source n that states the fact, at most 200 characters>}. A mechanism is written as a claim without a value. One fact states one thing. "
    "No fact without a quote. Skip what the sources do not state."
)


def normalize(text: str) -> str:
    """NFKC, straight quotes and dashes, one space for any white space (the comparison form of quotes and sources)."""
    t = unicodedata.normalize("NFKC", text or "")
    t = t.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-", 0x2212: "-", 0x00A0: " "})
    return " ".join(t.split())


def numbered_sources(context: str) -> Dict[int, str]:
    """n -> the text of all blocks `[n] Source: ...` of the numbered context (header lines left out)."""
    heads = list(HEADER_RE.finditer(context or ""))
    out: Dict[int, List[str]] = {}
    for i, m in enumerate(heads):
        if not m.group(1):
            continue
        end = heads[i + 1].start() if i + 1 < len(heads) else len(context)
        out.setdefault(int(m.group(1)), []).append(context[m.end():end])
    return {n: "\n".join(parts) for n, parts in out.items()}


def build_messages(context: str, aspects: Sequence[str], max_facts: int) -> List[Dict[str, str]]:
    listing = "\n".join(f"{i}. {a}" for i, a in enumerate(aspects, 1))
    user = (f"SOURCES\n\n{context}\n\nASPECTS\n{listing}\n\nExtract up to {max_facts} facts that cover these aspects "
            "(at least the most important ones for every aspect). Answer with the JSON object only.")
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def parse_facts(content: str) -> List[Dict[str, Any]]:
    """The list of fact objects from the model's answer ([] if it cannot be read)."""
    data: Any = None
    try:
        data = json.loads(content)
    except (ValueError, TypeError):
        m = re.search(r"\{.*\}|\[.*\]", content or "", re.S)
        if m:
            try:
                data = json.loads(m.group(0))
            except ValueError:
                data = None
    items = data.get("facts") if isinstance(data, dict) else data
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def verify_facts(raw: Sequence[Dict[str, Any]], sources: Dict[int, str], max_facts: int = DEFAULT_MAX_FACTS) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """(kept facts, dropped counts by reason). A fact is kept when source n is in the context and its quote is a substring of that source."""
    norm = {n: normalize(t) for n, t in sources.items()}
    kept: List[Dict[str, Any]] = []
    dropped = {"no_source": 0, "empty_quote": 0, "no_quote_match": 0, "over_limit": 0}
    for f in raw:
        try:
            n = int(f.get("source"))
        except (TypeError, ValueError):
            dropped["no_source"] += 1
            continue
        if n not in norm:
            dropped["no_source"] += 1
            continue
        quote = normalize(str(f.get("quote") or ""))
        if not quote:
            dropped["empty_quote"] += 1
            continue
        if quote.lower() not in norm[n].lower():
            dropped["no_quote_match"] += 1
            continue
        if len(kept) >= max_facts:
            dropped["over_limit"] += 1
            continue
        kept.append({"aspect": str(f.get("aspect") or "").strip(), "claim": str(f.get("claim") or "").strip(), "value": str(f.get("value") or "").strip(),
                     "unit": str(f.get("unit") or "").strip(), "source": n, "quote": str(f.get("quote") or "").strip()[:MAX_QUOTE]})
    return kept, {k: v for k, v in dropped.items() if v}


RULE = (
    "FACT SHEET. The facts below were extracted from the sources above and each has been checked against its source. Rule: every number, "
    "identifier, register bit, version or limit in your text must come from the fact sheet and carry its [n]; prose may explain mechanisms, "
    "but values only from the sheet. Build tables from the sheet. What the sheet does not contain, write as \"Not stated in the collected sources\"."
)


def _line(f: Dict[str, Any], with_quote: bool) -> str:
    val = f" = {f['value']}{(' ' + f['unit']) if f['unit'] else ''}" if f["value"] else ""
    q = f' | "{f["quote"]}"' if with_quote and f["quote"] else ""
    return f"- [{f['source']}] {f['aspect']}: {f['claim']}{val}{q}"


def writer_block(facts: Sequence[Dict[str, Any]], room_chars: int) -> Tuple[str, Dict[str, Any]]:
    """(the block for the writer prompt, how it was fitted). `room_chars` is what the prompt can still take: the sheet shrinks to it."""
    info: Dict[str, Any] = {"facts": len(facts), "shown": len(facts), "quotes": True, "block_chars": 0}
    if not facts or room_chars <= len(RULE) + 40:
        info.update(shown=0, quotes=False)
        return "", info
    budget = room_chars - len(RULE) - 2
    lines = [_line(f, True) for f in facts]
    if sum(len(x) + 1 for x in lines) > budget:  # first the quotes go
        info["quotes"] = False
        lines = [_line(f, False) for f in facts]
    shown, used = [], 0
    for ln in lines:
        if used + len(ln) + 1 > budget:
            break
        shown.append(ln)
        used += len(ln) + 1
    info["shown"] = len(shown)
    if not shown:
        return "", info
    block = RULE + "\n" + "\n".join(shown)
    info["block_chars"] = len(block)
    return block, info


def enabled() -> bool:
    return os.environ.get("FACT_SHEET_ENABLED", "true").strip().lower() in ("true", "1", "yes")


def max_facts() -> int:
    try:
        return max(1, min(80, int(os.environ.get("FACT_SHEET_MAX", DEFAULT_MAX_FACTS))))
    except ValueError:
        return DEFAULT_MAX_FACTS


async def _chat(messages: List[Dict[str, str]], model: str, provider: str) -> str:
    from .utils.llm import create_chat_completion  # inside the image only

    return str(await create_chat_completion(model=model, messages=messages, temperature=0.1, llm_provider=provider, stream=False,
                                            llm_kwargs={"num_predict": NUM_PREDICT, "format": "json"}))


try:  # the call is traced as kind `fact_sheet` in content.llm_calls
    from .llm_provider.generic.base import llm_kind as _llm_kind
    _chat = _llm_kind("fact_sheet")(_chat)
except Exception:  # pragma: no cover - outside the image
    pass


async def run_fact_sheet(numbered_context: str, aspects: Sequence[str], *, model: str, provider: str, query: str, kind: str,
                         chat: Any = None, timeout_s: Optional[float] = None) -> Dict[str, Any]:
    """Call 1. Returns {query, kind, aspects, facts, dropped, raw_count, seconds, error}; never raises."""
    t0 = time.monotonic()
    res: Dict[str, Any] = {"query": query, "kind": kind, "aspects": list(aspects), "facts": [], "dropped": {}, "raw_count": 0, "seconds": 0.0, "error": None}
    try:
        limit = timeout_s if timeout_s is not None else float(os.environ.get("FACT_SHEET_TIMEOUT_S", 300))
        answer = await asyncio.wait_for((chat or _chat)(build_messages(numbered_context, aspects, max_facts()), model, provider), timeout=limit)
        raw = parse_facts(answer)
        res["raw_count"] = len(raw)
        res["facts"], res["dropped"] = verify_facts(raw, numbered_sources(numbered_context), max_facts())
        if not res["facts"]:
            res["error"] = "empty" if not raw else "all facts dropped"
    except Exception as e:  # the writer goes on without the sheet
        res["error"] = f"{type(e).__name__}: {e}"[:300]
    res["seconds"] = round(time.monotonic() - t0, 1)
    return res
