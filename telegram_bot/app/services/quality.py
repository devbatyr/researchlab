import re
from typing import Any, Dict, List, Mapping, Optional, Tuple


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
