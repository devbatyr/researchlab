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


def strip_yaml_frontmatter(text: str) -> str:
    """Strip YAML frontmatter delimited by --- from the beginning of markdown."""
    stripped = (text or "").strip()
    if stripped.startswith("---"):
        end_idx = stripped.find("---", 3)
        if end_idx != -1:
            return stripped[end_idx + 3:].strip()
    return stripped


def prepare_preview(report_md: str, max_chars: int = 3500) -> str:
    """Prepare a plain-text preview snippet from the report content."""
    body = strip_yaml_frontmatter(report_md)
    if len(body) <= max_chars:
        return body
    return body[:max_chars - 50] + "\n\n[Полный текст отчёта прикреплён в файле ниже...]"
