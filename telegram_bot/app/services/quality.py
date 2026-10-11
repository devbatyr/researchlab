import re
from typing import List, Optional, Tuple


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
