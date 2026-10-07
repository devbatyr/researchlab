import html
from typing import Optional


def escape_html(text: Optional[str]) -> str:
    """Safely escape HTML entities for Telegram parse_mode='HTML'."""
    return html.escape(str(text or ""), quote=True)


def clip(text: Optional[str], max_chars: int) -> str:
    """Trim string to max_chars with ellipsis if needed."""
    s = str(text or "")
    if len(s) <= max_chars:
        return s
    return s[:max_chars - 3] + "..."


def prepare_preview(report_md: str, max_chars: int = 3500) -> str:
    """Prepare a plain-text preview snippet from the report content."""
    stripped = (report_md or "").strip()
    if len(stripped) <= max_chars:
        return stripped
    return stripped[:max_chars - 50] + "\n\n[Полный текст отчёта прикреплён в файлах ниже...]"
