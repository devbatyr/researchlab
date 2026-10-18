"""MP-50: the aspects offered for deepening after a run. A short model call (not the writer) reads the Coverage table and the facts; when the
call fails, the aspects of Coverage with status partial or not in sources are offered instead (domain/deepen.coverage_fallback).

Returns (aspects, source): source is "model" or "coverage"; never raises (the run goes on without the list when both fail: ([], "none")).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Sequence, Tuple

import aiohttp

from ..domain.deepen import MAX_ASPECTS, _dedupe, coverage_fallback

logger = logging.getLogger(__name__)

SCHEMA: Dict[str, Any] = {"type": "object", "properties": {"aspects": {"type": "array", "items": {"type": "string"}}}, "required": ["aspects"]}
PROMPT = (
    "Below are the coverage table and some facts of a finished technical report. Propose 3 or 4 aspects of the topic that deserve a "
    "separate, deeper report: the ones the sources cover thinly or not at all. Short noun phrases, 2 to 6 words each. Answer with JSON only: "
    '{"aspects": ["...", "..."]}.\n\n'
)


def build_prompt(report_md: str, facts: Sequence[Dict[str, Any]]) -> str:
    coverage = report_md.split("\n## References", 1)[0]
    coverage = coverage[coverage.find("## Coverage"):] if "## Coverage" in coverage else "(no coverage table)"
    claims = "\n".join(f"- {f.get('aspect')}: {f.get('claim')}" for f in list(facts)[:20] if f.get("claim"))
    return PROMPT + "COVERAGE:\n" + coverage[:4000] + "\n\nFACTS:\n" + (claims or "(none)")


async def _ask(prompt: str, base_url: str, model: str, timeout_s: float) -> List[str]:
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False, "think": False, "format": SCHEMA,
               "options": {"temperature": 0, "num_predict": 300}}
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{base_url}/api/chat", json=payload, timeout=aiohttp.ClientTimeout(total=timeout_s)) as r:
            r.raise_for_status()
            data = await r.json()
    items = json.loads((data.get("message") or {}).get("content", "{}")).get("aspects", [])
    return [str(a) for a in items] if isinstance(items, list) else []


async def suggest_aspects(report_md: str, facts: Sequence[Dict[str, Any]], base_url: str, model: str, timeout_s: float = 60.0) -> Tuple[List[str], str]:
    try:
        aspects = _dedupe(await _ask(build_prompt(report_md, facts), base_url, model, timeout_s))
        if aspects:
            return aspects, "model"
        logger.info("Deepen: the model gave no aspects; the coverage gives them")
    except Exception as e:  # the run is not failed by the offer
        logger.warning(f"Deepen aspects from the model failed: {type(e).__name__}: {e}")
    fallback = _dedupe(coverage_fallback(report_md))
    return (fallback, "coverage") if fallback else ([], "none")


__all__ = ["suggest_aspects", "build_prompt", "MAX_ASPECTS"]
