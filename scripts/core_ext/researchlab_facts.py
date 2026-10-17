"""MP-30: the fact sheet. Call 1 extracts atomic facts from the numbered sources, then the writer (call 2) gets the sheet next to the context.

  - call 1: SMART model, T = TEMPERATURE_FACTS (0.1), think by OLLAMA_THINK_CALLS (kind facts), JSON `{"facts": [...]}`, output limited by `num_predict`;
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

MAX_QUOTE = 150
MAX_CLAIM = 120
NUM_PREDICT = 5000
DEFAULT_MAX_FACTS = 40

SYSTEM_PROMPT = (
    "You extract facts from numbered sources for a technical report. Use ONLY the text of the sources below; never your own knowledge. "
    "Return a JSON object {\"facts\": [...]} and nothing else. Each fact has exactly these keys: \"aspect\" (one of the given aspects, copied "
    "exactly), \"claim\" (one short sentence, at most 120 characters), \"value\" (the number, identifier, register bit, version or limit the fact "
    "states; an empty string when there is none), \"unit\" (the unit of the value; an empty string when there is none), \"source\" (the number n "
    "of the source) and \"quote\" (a passage copied word for word from source n that states the fact, at most 150 characters). A mechanism is "
    "a claim with an empty value. One fact states one thing. No fact without a quote. Skip what the sources do not state. Keep every field short."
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


def source_names(context: str) -> Dict[str, int]:
    """name -> n of the blocks `[n] Source: <name>` (the name is the url of a web page, the file or section of a local document). The model
    sometimes writes the name in the field `source` instead of the number (B5-2: all facts of a local context were dropped as no_source)."""
    out: Dict[str, int] = {}
    for m in HEADER_RE.finditer(context or ""):
        if m.group(1):
            out.setdefault(m.group(2).strip().lower(), int(m.group(1)))
    return out


def _source_number(value: Any, names: Optional[Dict[str, int]]) -> Optional[int]:
    """The number of the source: an integer, `[n]` / `n` at the start of a string, or the name of the source."""
    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    text = str(value or "").strip()
    if names and text.lower() in names:  # the exact name of a source first (a name may start with digits)
        return names[text.lower()]
    m = re.match(r"^\[?(\d+)\]?(?:\D|$)", text)
    if m:
        return int(m.group(1))
    return None


def build_messages(context: str, aspects: Sequence[str], max_facts: int) -> List[Dict[str, str]]:
    listing = "\n".join(f"{i}. {a}" for i, a in enumerate(aspects, 1))
    user = (f"SOURCES\n\n{context}\n\nASPECTS\n{listing}\n\nExtract up to {max_facts} facts that cover these aspects "
            "(at least the most important ones for every aspect). Answer with the JSON object only.")
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def parse_facts_ex(content: str) -> Tuple[List[Dict[str, Any]], bool]:
    """(fact objects, truncated). When the answer is not valid JSON as a whole (cut at `num_predict`), every complete object before the cut is
    salvaged and truncated is True."""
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
    if data is not None:
        items = data.get("facts") if isinstance(data, dict) else data
        return ([x for x in items if isinstance(x, dict)] if isinstance(items, list) else []), False
    out: List[Dict[str, Any]] = []
    text = content or ""
    k = text.find('"facts"')
    start = text.find("[", k if k >= 0 else 0)
    if start < 0:
        return out, True
    dec = json.JSONDecoder()
    pos = start + 1
    while pos < len(text):
        while pos < len(text) and text[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(text) or text[pos] != "{":
            break
        try:
            obj, pos = dec.raw_decode(text, pos)
        except ValueError:
            break
        if isinstance(obj, dict):
            out.append(obj)
    return out, True


def parse_facts(content: str) -> List[Dict[str, Any]]:
    """The list of fact objects from the model's answer ([] if it cannot be read)."""
    return parse_facts_ex(content)[0]


def verify_facts(raw: Sequence[Dict[str, Any]], sources: Dict[int, str], max_facts: int = DEFAULT_MAX_FACTS,
                 names: Optional[Dict[str, int]] = None) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """(kept facts, dropped counts by reason). A fact is kept when source n is in the context and its quote is a substring of that source."""
    norm = {n: normalize(t) for n, t in sources.items()}
    kept: List[Dict[str, Any]] = []
    dropped = {"no_source": 0, "empty_quote": 0, "no_quote_match": 0, "over_limit": 0}
    for f in raw:
        n = _source_number(f.get("source"), names)
        if n is None:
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
        kept.append({"aspect": str(f.get("aspect") or "").strip(), "claim": str(f.get("claim") or "").strip()[:MAX_CLAIM], "value": str(f.get("value") or "").strip(),
                     "unit": str(f.get("unit") or "").strip(), "source": n, "quote": str(f.get("quote") or "").strip()[:MAX_QUOTE]})
    return kept, {k: v for k, v in dropped.items() if v}


RULE = (
    "FACT SHEET. The facts below were extracted from the sources above and each has been checked against its source. Prefer values from the fact "
    "sheet. Any other number, identifier, register bit, version or limit must appear in the sources above and carry its [n]; never from memory. "
    "Build tables from the sheet where it has the values. This sheet does not replace the structure the instructions below ask for."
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


def enabled(kind: str = "research_report") -> bool:
    """FACT_SHEET_ENABLED and the report type is in FACT_SHEET_REPORT_TYPES (default research_report,detailed_report)."""
    if os.environ.get("FACT_SHEET_ENABLED", "true").strip().lower() not in ("true", "1", "yes"):
        return False
    types = {t.strip() for t in os.environ.get("FACT_SHEET_REPORT_TYPES", "research_report,detailed_report").split(",")}
    return kind in types


def max_facts() -> int:
    try:
        return max(1, min(80, int(os.environ.get("FACT_SHEET_MAX", DEFAULT_MAX_FACTS))))
    except ValueError:
        return DEFAULT_MAX_FACTS


async def _chat(messages: List[Dict[str, str]], model: str, provider: str) -> str:
    from .utils.llm import create_chat_completion  # inside the image only
    from .llm_provider.generic.base import temperature_for  # MP-33: TEMPERATURE_FACTS (0.1)

    return str(await create_chat_completion(model=model, messages=messages, temperature=temperature_for("facts"), llm_provider=provider, stream=False,
                                            llm_kwargs={"num_predict": NUM_PREDICT, "format": "json"}))


try:  # the call is traced as kind `fact_sheet` in content.llm_calls
    from .llm_provider.generic.base import llm_kind as _llm_kind
    _chat = _llm_kind("fact_sheet")(_chat)
except Exception:  # pragma: no cover - outside the image
    pass


async def run_fact_sheet(numbered_context: str, aspects: Sequence[str], *, model: str, provider: str, query: str, kind: str,
                         chat: Any = None, timeout_s: Optional[float] = None, verify_context: Optional[str] = None,
                         limit: Optional[int] = None) -> Dict[str, Any]:
    """Call 1 (`verify_context`: the numbered text the quotes are checked against when it is not the text sent, `limit`: facts asked for). Returns {query, kind, aspects, facts, dropped, raw_count, truncated, seconds, error}; never raises."""
    t0 = time.monotonic()
    res: Dict[str, Any] = {"query": query, "kind": kind, "aspects": list(aspects), "facts": [], "dropped": {}, "raw_count": 0, "truncated": False, "seconds": 0.0, "error": None}
    try:
        t_limit = timeout_s if timeout_s is not None else float(os.environ.get("FACT_SHEET_TIMEOUT_S", 300))
        answer = await asyncio.wait_for((chat or _chat)(build_messages(numbered_context, aspects, limit or max_facts()), model, provider), timeout=t_limit)
        raw, res["truncated"] = parse_facts_ex(answer)
        res["raw_count"] = len(raw)
        checked = verify_context if verify_context is not None else numbered_context
        res["facts"], res["dropped"] = verify_facts(raw, numbered_sources(checked), limit or max_facts(), source_names(checked))
        if not res["facts"]:
            res["error"] = "empty" if not raw else "all facts dropped"
    except Exception as e:  # the writer goes on without the sheet
        res["error"] = f"{type(e).__name__}: {e}"[:300]
    res["seconds"] = round(time.monotonic() - t0, 1)
    return res


def distribute(main_facts: Optional[Sequence[Dict[str, Any]]], subtopic_context: str, query: str) -> Optional[Dict[str, Any]]:
    """Detailed report: the facts of the one sheet (built from the main context) that a subtopic report can use. A fact goes to the subtopic
    when its source is in the subtopic's numbered context (the numbers are the run's) and its quote is still a substring of that source there.
    None when there is no main sheet."""
    if not main_facts:
        return None
    facts, _ = verify_facts([dict(f) for f in main_facts], numbered_sources(subtopic_context), 1000)
    return {"query": query, "kind": "subtopic_report", "distributed": True, "facts": facts, "from_main": len(main_facts)}


async def run_main_fact_sheet(numbered_context: str, built: Dict[str, Any], headers: Any, query: str, config: Any, websocket: Any,
                              number: Any = None, registry: Any = None) -> None:
    """Detailed report, at the introduction: one sheet from the main research context, kept on the run's log handler for the subtopic reports.
    MP-14: the one second search pass on the gaps of this sheet; its new chunks are kept for the subtopic reports (`_researchlab_gap_chunks`)."""
    if websocket is None or not enabled("detailed_report") or not built.get("built"):
        return
    asp = headers.get("aspects") if isinstance(headers, dict) else None
    asp = asp if isinstance(asp, list) and len(asp) >= 2 else [query]
    res = await run_fact_sheet(numbered_context, asp, model=config.smart_llm_model, provider=config.smart_llm_provider, query=query, kind="detailed_main")
    gap_stats = None
    if res["facts"] and not res["error"] and number is not None:
        try:
            try:
                from . import researchlab_gaps as gaps
            except ImportError:  # pragma: no cover - outside the image
                import researchlab_gaps as gaps  # type: ignore[no-redef]
            gp = await gaps.gap_pass(getattr(websocket, "_researchlab_conductor", None), query, headers, asp, res["facts"], websocket, numbered_context)
            if gp is not None:
                gap_stats = gp["stats"]
                if gp["text"]:
                    new_numbered = number(gp["text"], registry)
                    websocket._researchlab_gap_chunks = gp["text"]
                    gap_stats["new_chunks"] = len(gaps.split_blocks(gp["text"]))
                    gap_stats["new_primary"] = gaps.merge_context("", gp["text"], headers.get("source_tiers") if isinstance(headers, dict) else None)["new_primary"]
                    before = len(res["facts"])
                    res["facts"], gres = await gaps.add_facts(res["facts"], new_numbered, gp["gaps"], asp, model=config.smart_llm_model,
                                                              provider=config.smart_llm_provider, query=query, verify_context=new_numbered)
                    gap_stats["facts_added"] = len(res["facts"]) - before
                    res["gap_sheet"] = {k: gres[k] for k in ("raw_count", "truncated", "dropped", "seconds", "error")}
        except Exception as e:  # the pass never stops the run
            gap_stats = gap_stats or {"enabled": True, "queries": 0}
            gap_stats["error"] = gap_stats.get("error") or f"{type(e).__name__}: {e}"[:200]
    try:
        websocket._researchlab_facts = res["facts"] or None
        if hasattr(websocket, "send_json"):
            await websocket.send_json({"fact_sheet": dict(res)})
            if gap_stats is not None:
                await websocket.send_json({"context_stats": {"kind": "gap_search", "label": query, "gap_search": gap_stats}})
    except Exception:
        pass
