"""MP-31: aspects of a topic. Deterministic parse first (domain/coverage.py); a model is asked only for fewer than 2 aspects."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Sequence

import aiohttp

from ..domain.coverage import parse_topic_aspects

logger = logging.getLogger(__name__)

SCHEMA: Dict[str, Any] = {"type": "object", "properties": {"aspects": {"type": "array", "items": {"type": "string"}}}, "required": ["aspects"]}
PROMPT = ("List 3 to 5 distinct aspects (short noun phrases, 2 to 6 words each) that a technical research report on the topic below must cover. "
          'Answer with JSON only: {"aspects": ["...", "..."]}.\n\nTopic: ')


def pick_model(tags: Sequence[str], fast: str, smart: str) -> str:
    """The FAST model when the server has it, else the SMART one."""
    names = set(tags)
    return fast if fast in names else smart


async def _installed(session: aiohttp.ClientSession, base_url: str) -> List[str]:
    async with session.get(f"{base_url}/api/tags", timeout=aiohttp.ClientTimeout(total=10)) as r:
        r.raise_for_status()
        return [m.get("name", "") for m in (await r.json()).get("models", [])]


async def model_aspects(topic: str, base_url: str, fast: str, smart: str, timeout_s: float = 60.0) -> List[str]:
    """3-5 aspects from a model (JSON, think=false, num_predict 300); [] on any failure."""
    try:
        async with aiohttp.ClientSession() as session:
            model = pick_model(await _installed(session, base_url), fast, smart)
            payload = {"model": model, "messages": [{"role": "user", "content": PROMPT + topic}], "stream": False, "think": False,
                       "format": SCHEMA, "options": {"temperature": 0, "num_predict": 300}}
            async with session.post(f"{base_url}/api/chat", json=payload, timeout=aiohttp.ClientTimeout(total=timeout_s)) as r:
                r.raise_for_status()
                data = await r.json()
        items = json.loads((data.get("message") or {}).get("content", "{}")).get("aspects", [])
        out: List[str] = []
        for a in items if isinstance(items, list) else []:
            a = " ".join(str(a).split()).strip(" .;:")
            if a and a.lower() not in {x.lower() for x in out}:
                out.append(a)
        return out[:5]
    except Exception as e:  # the run goes on with the aspects it has
        logger.warning(f"Aspects from the model failed: {type(e).__name__}: {e}")
        return []


async def resolve_aspects(topic: str, base_url: str, fast: str, smart: str, timeout_s: float = 60.0) -> List[str]:
    aspects = parse_topic_aspects(topic)
    if len(aspects) >= 2:
        return aspects
    return aspects + [a for a in await model_aspects(topic, base_url, fast, smart, timeout_s) if a.lower() not in {x.lower() for x in aspects}]
