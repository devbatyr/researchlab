"""MP-41 step 2: an LLM judge that checks claims of a report against the chunks of the sources they cite (Ollama directly).

Not called from runner.py yet: integration waits for the decision on the offline measurement (plans/04 section 7).

Input: claims (a sentence or a table row with its `[n]`) and the chunks of the cited sources only, each source under the header
`[n] Source: <url> | Tier: .. | Type: .. | Version: ..`. Claims that cite the same set of sources go into one call (at most
MAX_CLAIMS_PER_CALL per call). Output per claim: {verdict, reason, quote}; verdict is one of VERDICTS.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import aiohttp

from ..domain.grounding import (
    analyze_citations,
    extract_citations,
    remove_sources_sections,
    report_units,
    source_texts,
    strip_grounding_annotations,
    strip_non_prose,
)
from ..domain.source_meta import is_old_marker, source_type, tier, version
from .quality import parse_source_headers

VERDICTS = ("supported", "not_supported", "contradicted", "cannot_tell", "proposal_or_outdated")
MAX_CLAIMS_PER_CALL = 20
MAX_SOURCE_CHARS = 14000  # per call, over all cited sources: chunks that share words with the claims are kept
JUDGE_TIMEOUT_S = 180  # the whole judge pass of one run

SYSTEM_PROMPT = """You are a strict fact checker. You get SOURCES (numbered, each with a header line) and CLAIMS taken from a report. \
Each claim cites the sources by number. Judge every claim ONLY against the text of the sources given. Never use your own knowledge \
about the topic to fill gaps.

Verdicts:
- supported: the source text states the claim, or its meaning, including the numbers, names and the register/flag/function the claim is about.
- not_supported: the source text does not say it (the claim adds details, names a different parameter, or the relevant passage is missing).
- contradicted: the source text says something that conflicts with the claim (another value, another register, the opposite behaviour).
- proposal_or_outdated: the claim restates the source correctly, but the source header shows Type mailing-list or article (a patch, RFC \
or proposal that may not be merged) or Version marked (old) / an older version, and the claim presents it as the current, merged API or behaviour.
- cannot_tell: the sources are too short or unclear to decide.

For every claim give a short reason (at most 15 words) and, when the verdict is supported, contradicted or proposal_or_outdated, a quote copied \
word for word from the source (at most 200 characters; empty string otherwise). Answer with JSON only."""

VERDICT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "verdict": {"type": "string", "enum": list(VERDICTS)},
                    "reason": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["id", "verdict", "reason", "quote"],
            },
        }
    },
    "required": ["verdicts"],
}


@dataclass
class Source:
    n: int
    url: str
    text: str
    tier: Optional[str] = None
    type: Optional[str] = None
    version: Optional[str] = None
    old: bool = False

    def header(self) -> str:
        parts = f"[{self.n}] Source: {self.url}"
        if self.tier:
            parts += f" | Tier: {self.tier}"
        if self.type:
            parts += f" | Type: {self.type}"
        if self.version:
            parts += f" | Version: {self.version}" + (" (old)" if self.old else "")
        return parts


@dataclass
class Claim:
    id: int
    text: str
    cited: Tuple[int, ...] = ()


# R-3.2: lines of a report that admit a gap ("Not stated in the collected sources", "not specified in the sources") are not claims
_GAP_RE = re.compile(
    r"\bnot\s+(?:explicitly\s+|specifically\s+|clearly\s+)?(?:stated|specified|mentioned|provided|given|described|documented|available|found|quantified|defined)"
    r"\s+(?:in|by)\s+(?:any\s+of\s+)?(?:the\s+)?(?:collected\s+|provided\s+|available\s+|cited\s+|given\s+)?(?:sources?|documentation|snippets|context)\b"
    r"|\bno\s+(?:information|data)\s+(?:is\s+)?(?:available\s+|provided\s+|found\s+)?(?:in|from)\s+the\s+(?:collected\s+)?sources\b",
    re.I,
)


def is_gap_statement(text: str) -> bool:
    """A sentence or table row that says the sources do not give something: nothing to check it against."""
    return bool(_GAP_RE.search(text))


@dataclass
class JudgeStats:
    skipped_gap_statements: int = 0
    calls: int = 0
    seconds: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    failed_calls: int = 0
    timeout: bool = False
    per_call: List[Dict[str, Any]] = field(default_factory=list)


_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}|\d+(?:\.\d+)?")


def select_chunks(text: str, claims: Sequence[Claim], limit: int = MAX_SOURCE_CHARS) -> str:
    """The whole text if it fits, else pieces of ~1000 characters that share words with the claims (in the original order)."""
    if len(text) <= limit:
        return text
    pieces = [text[i:i + 1000] for i in range(0, len(text), 1000)]
    want = {w.lower() for c in claims for w in _WORD.findall(c.text)}
    scored = sorted(range(len(pieces)), key=lambda i: -sum(1 for w in set(_WORD.findall(pieces[i].lower())) if w in want))
    keep, used = [], 0
    for i in scored:
        if used + len(pieces[i]) > limit:
            continue
        keep.append(i)
        used += len(pieces[i])
    return "\n[...]\n".join(pieces[i] for i in sorted(keep))


def group_claims(claims: Sequence[Claim]) -> List[Tuple[Tuple[int, ...], List[Claim]]]:
    """Claims that cite the same set of sources share a call; a group is cut into batches of MAX_CLAIMS_PER_CALL."""
    groups: Dict[Tuple[int, ...], List[Claim]] = {}
    for c in claims:
        groups.setdefault(tuple(sorted(set(c.cited))), []).append(c)
    out: List[Tuple[Tuple[int, ...], List[Claim]]] = []
    for key, items in groups.items():
        for i in range(0, len(items), MAX_CLAIMS_PER_CALL):
            out.append((key, items[i:i + MAX_CLAIMS_PER_CALL]))
    return out


def build_messages(sources: Sequence[Source], claims: Sequence[Claim]) -> List[Dict[str, str]]:
    blocks = [f"{s.header()}\n{select_chunks(s.text, claims, MAX_SOURCE_CHARS // max(len(sources), 1))}" for s in sources]
    listing = "\n".join(f"{c.id}. {c.text}" for c in claims)
    user = "SOURCES\n\n" + "\n\n".join(blocks) + "\n\nCLAIMS\n" + listing + \
        '\n\nAnswer: {"verdicts":[{"id":<claim number>,"verdict":"...","reason":"...","quote":"..."}, ...]} with one entry per claim.'
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def parse_verdicts(content: str, ids: Sequence[int]) -> Dict[int, Dict[str, str]]:
    """{claim id: {verdict, reason, quote}}; a claim the model skipped or a bad verdict becomes cannot_tell."""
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
    items = data.get("verdicts") if isinstance(data, Mapping) else data
    out: Dict[int, Dict[str, str]] = {}
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, Mapping):
            continue
        try:
            cid = int(it.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        verdict = str(it.get("verdict", "")).strip().lower()
        out[cid] = {"verdict": verdict if verdict in VERDICTS else "cannot_tell",
                    "reason": str(it.get("reason", ""))[:300], "quote": str(it.get("quote", ""))[:400]}
    for i in ids:
        out.setdefault(i, {"verdict": "cannot_tell", "reason": "no verdict returned", "quote": ""})
    return out


async def _chat(session: aiohttp.ClientSession, base_url: str, model: str, messages: List[Dict[str, str]], think: bool,
                num_ctx: int, timeout_s: float, num_predict: int) -> Dict[str, Any]:
    payload = {"model": model, "messages": messages, "stream": False, "think": think, "format": VERDICT_SCHEMA,
               "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": num_predict}}
    async with session.post(f"{base_url}/api/chat", json=payload, timeout=aiohttp.ClientTimeout(total=timeout_s)) as resp:
        resp.raise_for_status()
        return await resp.json()  # type: ignore[no-any-return]


async def judge_claims(sources: Mapping[int, Source], claims: Sequence[Claim], *, base_url: str, model: str, think: bool = False,
                       num_ctx: int = 32768, deadline_s: float = JUDGE_TIMEOUT_S, num_predict: int = 4096) -> Tuple[Dict[int, Dict[str, str]], JudgeStats]:
    """Verdicts for all claims; calls run one after another; when the deadline passes the rest is left out and stats.timeout is set."""
    stats = JudgeStats()
    verdicts: Dict[int, Dict[str, str]] = {}
    gaps = [c for c in claims if is_gap_statement(c.text)]
    for c in gaps:  # a deterministic filter before the judge: these lines are not claims
        verdicts[c.id] = {"verdict": "skipped_gap", "reason": "admits a gap in the sources", "quote": ""}
    stats.skipped_gap_statements = len(gaps)
    claims = [c for c in claims if c.id not in verdicts]
    started = time.monotonic()
    async with aiohttp.ClientSession() as session:
        for key, batch in group_claims(claims):
            left = deadline_s - (time.monotonic() - started)
            if left <= 1:
                stats.timeout = True
                break
            srcs = [sources[n] for n in key if n in sources]
            if not srcs:
                verdicts.update({c.id: {"verdict": "cannot_tell", "reason": "cited source not in the context", "quote": ""} for c in batch})
                continue
            t0 = time.monotonic()
            local = [Claim(i, c.text, c.cited) for i, c in enumerate(batch, 1)]  # the model sees numbers 1..k of its own call
            try:
                resp = await _chat(session, base_url, model, build_messages(srcs, local), think, num_ctx, left, num_predict)
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                stats.failed_calls += 1
                stats.timeout = stats.timeout or isinstance(e, asyncio.TimeoutError)
                continue
            dt = time.monotonic() - t0
            stats.calls += 1
            stats.seconds += dt
            stats.prompt_tokens += int(resp.get("prompt_eval_count") or 0)
            stats.output_tokens += int(resp.get("eval_count") or 0)
            stats.per_call.append({"claims": len(batch), "seconds": round(dt, 2), "prompt_tokens": resp.get("prompt_eval_count"),
                                   "output_tokens": resp.get("eval_count")})
            parsed = parse_verdicts((resp.get("message") or {}).get("content", ""), [c.id for c in local])
            verdicts.update({batch[i - 1].id: parsed[i] for i in parsed if 1 <= i <= len(batch)})
    return verdicts, stats


def is_error_verdict(verdict: str) -> bool:
    """The classes that become a mark in the report: everything but supported / cannot_tell."""
    return verdict in ("not_supported", "contradicted", "proposal_or_outdated")


def make_source(n: int, url: str, text: str, headers: Mapping[str, Mapping[str, Any]], profile: Optional[Mapping[str, Any]]) -> Source:
    """Header fields from the context header when it has them, else from the URL and the text (traces before core 0.3.15)."""
    h = headers.get(url)
    if h:
        return Source(n, url, text, h["tier"], h["type"], h["version"], bool(h["old"]))
    ver = version(url, "")
    typ = source_type(url, "", text)
    if re.match(r"^https?://(?:www\.)?lwn\.net/Articles/\d+", url, re.I):
        typ = "article"
    return Source(n, url, text, tier(url, profile), typ, ver, is_old_marker(url, ver))


async def judge_report(report_md: str, context_chunks: Sequence[str], source_map: Mapping[int, str], *, base_url: str, model: str,
                       think: bool = False, timeout_s: float = JUDGE_TIMEOUT_S, profile: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """One judge pass over a report (MP-41 step 2, wiring): every sentence or table row with `[n]` against the chunks of the sources it cites.

    Returns the `quality.judge` block: model, claims, verdict counts, flagged [{id, verdict, reason, quote, cited, claim}], seconds, timeout,
    skipped_gap and `unsupported` (not_supported + contradicted + proposal_or_outdated). The report text is never changed.
    """
    text, _ = remove_sources_sections(strip_grounding_annotations(report_md))
    cited = set(analyze_citations(text, source_map)["cited"])
    texts = source_texts("\n\n".join(context_chunks), source_map) if source_map else {}
    headers = parse_source_headers(list(context_chunks))
    sources = {n: make_source(n, source_map[n], t, headers, profile) for n, t in texts.items() if n in cited}
    claims: List[Claim] = []
    for u in report_units(strip_non_prose(text)):
        cites = tuple(sorted({n for n in extract_citations(u) if n in source_map}))
        if cites and not u.strip().startswith("citations"):
            claims.append(Claim(len(claims) + 1, re.sub(r"^[\-\*]\s+", "", u.strip()), cites))
    started = time.monotonic()
    verdicts, stats = await judge_claims(sources, claims, base_url=base_url, model=model, think=think, deadline_s=timeout_s,
                                         num_predict=6144 if think else 2048)
    flagged = [{"id": c.id, "verdict": verdicts[c.id]["verdict"], "reason": verdicts[c.id]["reason"], "quote": verdicts[c.id]["quote"],
                "cited": list(c.cited), "claim": c.text[:300]}
               for c in claims if c.id in verdicts and is_error_verdict(verdicts[c.id]["verdict"])]
    counts: Dict[str, int] = {}
    for v in verdicts.values():
        counts[v["verdict"]] = counts.get(v["verdict"], 0) + 1
    return {"model": model, "think": think, "claims": len(claims), "judged": len(verdicts), "verdicts": counts, "flagged": flagged,
            "unsupported": len(flagged), "seconds": round(time.monotonic() - started, 1), "timeout": stats.timeout,
            "failed_calls": stats.failed_calls, "skipped_gap": stats.skipped_gap_statements}


def judge_banner_line(judge: Mapping[str, Any], max_items: int = 5) -> str:
    """`⚖️ судья: N пометок` and a short list; '' when nothing was flagged."""
    flagged = judge.get("flagged") or []
    if not flagged:
        return ""
    items = "; ".join(f"#{f['id']} {f['verdict']} " + ",".join(f"[{n}]" for n in f["cited"]) + f" «{f['claim'][:50].strip()}»" for f in flagged[:max_items])
    more = f" (+{len(flagged) - max_items})" if len(flagged) > max_items else ""
    return f"> ⚠️ **Warning: judge.** ⚖️ судья: {len(flagged)} пометок — {items}{more}"
