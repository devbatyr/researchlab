from typing import Optional, Tuple


def check_report_quality(report_content: str, min_chars: int = 500) -> Tuple[bool, Optional[str]]:
    """Validate report length and basic structure."""
    stripped = (report_content or "").strip()
    if not stripped:
        return False, "Отчёт полностью пуст"
    if len(stripped) < min_chars:
        return False, f"Длина отчёта ({len(stripped)} симв.) меньше минимального порога ({min_chars} симв.)"
    return True, None
