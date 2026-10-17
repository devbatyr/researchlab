import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from ..domain.grounding import _SOURCE_HEAD, extract_citations, remove_sources_sections, strip_grounding_annotations
from ..domain.source_meta import doc_key, host_of, version_key


def check_report_quality(report_content: str, min_chars: int = 500) -> Tuple[bool, Optional[str]]:
    """Validate report length and basic structure."""
    stripped = (report_content or "").strip()
    if not stripped:
        return False, "Отчёт полностью пуст"
    if len(stripped) < min_chars:
        return False, f"Длина отчёта ({len(stripped)} симв.) меньше минимального порога ({min_chars} симв.)"
    return True, None


def check_report_truncated(report_content: str) -> Tuple[bool, List[str]]:
    """Check if report generation was cut off/truncated mid-output (G5).

    Returns (is_truncated, reasons).
    Criteria:
      - Missing Conclusion / Summary section.
      - Broken / incomplete last line before sources (e.g., unclosed markdown table row,
        dangling header, unclosed link/bracket).
    """
    stripped = (report_content or "").strip()
    if not stripped:
        return True, ["Отчёт полностью пуст"]

    # Strip YAML frontmatter if present
    if stripped.startswith("---"):
        end_idx = stripped.find("---", 3)
        if end_idx != -1:
            stripped = stripped[end_idx + 3:].strip()

    # Find sources section to evaluate the main report body before sources
    sources_pattern = re.compile(
        r"(?im)^(?:#{1,6}\s+|\*{2}\s*)(?:\d+[\.\)]\s*)?(?:"
        r"Sources|References|Reference\s+List|Source\s+Documents|Sources\s+and\s+References|"
        r"Bibliography|Источники|Ссылки|Список литературы|Список источников|Список использованных источников"
        r")\s*:?\*{0,2}\s*$"
    )
    m = sources_pattern.search(stripped)
    pre_sources = stripped[:m.start()].strip() if m else stripped.strip()

    lines = [line.strip() for line in pre_sources.splitlines() if line.strip()]
    if not lines:
        return True, ["Отчёт не содержит содержательного текста"]

    reasons: List[str] = []

    # 1. Conclusion / Summary check
    conclusion_pattern = re.compile(
        r"(?im)^#{1,6}\s+(?:\d+[\.\)]\s*)?(?:"
        r".*?\b(?:Conclusion|Conclusions|Concluding|Key Findings|Takeaways|Outro|Заключение|Выводы|Итоги)\b|"
        r"(?:(?!Executive\b|Brief\b)\b\w+\s+)*Summary\b|"
        r"Сводка\b"
        r")"
    )
    has_conclusion = bool(conclusion_pattern.search(pre_sources))
    if not has_conclusion:
        reasons.append("Missing Conclusion/Summary section")

    # 2. Broken last line before sources check
    last_line = lines[-1]
    if last_line.startswith("#"):
        reasons.append(f"Dangling header at end: {last_line}")
    elif last_line.startswith("|") and not last_line.endswith("|"):
        reasons.append(f"Incomplete markdown table row: {last_line}")
    elif last_line.count("[") > last_line.count("]") or last_line.count("(") > last_line.count(")"):
        reasons.append(f"Unclosed link or bracket: {last_line}")

    is_truncated = bool(reasons)
    return is_truncated, reasons


PROMPT_MARGIN_TOKENS = 1024


def extract_llm_stats(trace: Any, num_ctx: int) -> Dict[str, Any]:
    """Prompt-size quality fields from trace.json -> content.llm_calls (MP-03, D-18).

    Returns {} when the trace has no usable llm_calls (old core, missing metadata), so nothing is added then.
    llm_retries: number of calls the core repeated (retry_reason set, e.g. "empty_content"); no banner for it.
    prompt_truncation_risk: the largest prompt came within PROMPT_MARGIN_TOKENS of num_ctx, where Ollama silently
    drops the beginning of the prompt (the system instructions).
    """
    content = trace.get("content") if isinstance(trace, Mapping) else None
    calls = content.get("llm_calls") if isinstance(content, Mapping) else None
    if not isinstance(calls, list):
        return {}
    counts = [
        c["prompt_eval_count"]
        for c in calls
        if isinstance(c, Mapping)
        and isinstance(c.get("prompt_eval_count"), int)
        and not isinstance(c.get("prompt_eval_count"), bool)
    ]
    retries = sum(1 for c in calls if isinstance(c, Mapping) and c.get("retry_reason"))
    stats: Dict[str, Any] = {}
    if counts:
        max_tokens = max(counts)
        stats["max_prompt_tokens"] = max_tokens
        stats["prompt_truncation_risk"] = max_tokens >= num_ctx - PROMPT_MARGIN_TOKENS
    if stats or retries:
        stats["llm_retries"] = retries
    return stats


def add_prompt_truncation_banner(report_md: str, max_prompt_tokens: int, num_ctx: int) -> str:
    """Prepend the context-limit warning line; same style as the grounding banner lines."""
    line = (
        f"> ⚠️ **Warning: Prompt near context limit.** The largest LLM prompt of this run was {max_prompt_tokens} "
        f"tokens of {num_ctx}; Ollama may have silently cut the beginning of it (the system instructions)."
    )
    return f"{line}\n{report_md}" if report_md.startswith("> ⚠️") else f"{line}\n\n{report_md}"


# ---- MP-42: stale and weak sources, MP-45: quality gates v2 ---------------------------------------------------------------------

WEAK_TYPES = ("mailing-list", "article")  # proposals and articles that may describe unmerged work (2.1-c, R-2.1.1)
_HEAD_FIELD = {
    "tier": re.compile(r"\| Tier: ([^|\n(]*)"),
    "type": re.compile(r"\| Type: ([a-z-]+)"),
    "version": re.compile(r"\| Version: ([^|\n(]*?)\s*(\(old\))?\s*(?:\||$)"),
}


def parse_source_headers(context_chunks: List[str]) -> Dict[str, Dict[str, Any]]:
    """url -> {tier, type, version, old} from the `[n] Source: <url> | Tier: .. | Type: .. | Version: .. (old)` headers of the writer
    contexts (core 0.3.15+). Empty for a trace whose headers carry no metadata."""
    out: Dict[str, Dict[str, Any]] = {}
    for ctx in context_chunks:
        for m in _SOURCE_HEAD.finditer(ctx):
            fields = m.group(3) or ""
            if not fields:
                continue
            url = m.group(2).strip()
            tier = _HEAD_FIELD["tier"].search(fields)
            typ = _HEAD_FIELD["type"].search(fields)
            ver = _HEAD_FIELD["version"].search(fields + " |")
            out.setdefault(url, {
                "tier": tier.group(1).strip() if tier else None,
                "type": typ.group(1) if typ else None,
                "version": ver.group(1).strip() if ver and ver.group(1).strip() else None,
                "old": bool(ver and ver.group(2)),
            })
    return out


def source_flags(context_chunks: List[str], source_map: Mapping[int, str], cited: List[int]) -> Dict[str, List[Dict[str, Any]]]:
    """Cited sources that are older than the newest version of the same document found in the context (or carry the `(old)` marker)
    and cited proposals / articles. Empty lists when the headers have no metadata (traces before core 0.3.15)."""
    headers = parse_source_headers(context_chunks)
    newest: Dict[str, Tuple[tuple, str]] = {}
    for url, h in headers.items():
        if h["version"]:
            k = version_key(h["version"])
            key = doc_key(url)
            if key not in newest or k > newest[key][0]:
                newest[key] = (k, h["version"])
    stale: List[Dict[str, Any]] = []
    weak: List[Dict[str, Any]] = []
    for n in sorted(set(cited)):
        src = source_map.get(n)
        hdr = headers.get(src) if src else None
        if not hdr or not src:
            continue
        top = newest.get(doc_key(src))
        if hdr["version"] and (hdr["old"] or (top and version_key(hdr["version"]) < top[0])):
            stale.append({"n": n, "url": src, "version": hdr["version"], "newest_version": top[1] if top and top[0] > version_key(hdr["version"]) else None})
        if hdr["type"] in WEAK_TYPES:
            weak.append({"n": n, "url": src, "type": hdr["type"]})
    return {"stale_sources": stale, "weak_sources": weak}


def sources_banner_line(stale: List[Mapping[str, Any]], weak: List[Mapping[str, Any]]) -> str:
    """`Sources older than the newest found: [3] doc.dpdk.org 16.04 (newest 21.02); proposals / articles: [7]`, '' when both are empty."""
    parts = []
    if stale:
        items = ", ".join(
            f"[{s['n']}] {host_of(s['url'])} {s['version']}" + (f" (newest {s['newest_version']})" if s.get("newest_version") else "")
            for s in stale
        )
        parts.append(f"Sources older than the newest found: {items}")
    if weak:
        parts.append("proposals / articles: " + ", ".join(f"[{w['n']}]" for w in weak))
    return ("> ⚠️ **Warning: weak sources.** " + "; ".join(parts)) if parts else ""


def add_sources_banner(report_md: str, line: str) -> str:
    if not line:
        return report_md
    return f"{line}\n{report_md}" if report_md.startswith("> ⚠️") else f"{line}\n\n{report_md}"


def citations_per_1k(report_md: str) -> float:
    """Citation marks `[n]` per 1000 words of the report text (banners, earlier markers and the sources / References section are not counted)."""
    text, _ = remove_sources_sections(strip_grounding_annotations(report_md))
    words = len(re.findall(r"\w+", re.sub(r"```.*?(?:```|\Z)", "", text, flags=re.S)))
    return round(1000 * len(extract_citations(text)) / words, 2) if words else 0.0


def quality_v2(report_md: str, context_chunks: List[str], source_map: Mapping[int, str], cited: List[int],
               uncited_facts: int, context_block: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """MP-45 fields (coverage_pct and facts_count wait for MP-31 / MP-30; max_prompt_tokens comes from extract_llm_stats):
    citations_per_1k, uncited_facts, primary_share (taken from quality.context, not recomputed), the stale / weak source lists (MP-42) and
    their counts, judge_unsupported (None until MP-41)."""
    flags = source_flags(context_chunks, source_map, cited) if source_map else {"stale_sources": [], "weak_sources": []}
    return {
        "citations_per_1k": citations_per_1k(report_md),
        "uncited_facts": uncited_facts,
        "primary_share": context_block.get("primary_share") if context_block else None,
        "stale_sources": flags["stale_sources"],
        "weak_sources": flags["weak_sources"],
        "stale_sources_count": len(flags["stale_sources"]),
        "weak_sources_count": len(flags["weak_sources"]),
        "judge_unsupported": None,
    }


def history_quality_str(quality: Any) -> str:
    """` | 📎 12.3/1k | 🏛 34% | ⚖️ —`: citations per 1000 words, primary share of the context, unsupported claims of the judge (— if null / absent)."""
    q = quality if isinstance(quality, Mapping) else {}
    cit, prim, judge = q.get("citations_per_1k"), q.get("primary_share"), q.get("judge_unsupported")
    cit_s = f"{cit:g}/1k" if isinstance(cit, (int, float)) and not isinstance(cit, bool) else "—"
    prim_s = f"{round(100 * prim)}%" if isinstance(prim, (int, float)) and not isinstance(prim, bool) else "—"
    judge_s = str(judge) if isinstance(judge, int) and not isinstance(judge, bool) else "—"
    return f" | 📎 {cit_s} | 🏛 {prim_s} | ⚖️ {judge_s}"
