import html
import re
from typing import List, Optional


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


def extract_summary(report_md: str, max_chars: int = 3500) -> str:
    """Extract summary section (Заключение, Выводы, Conclusion, Summary) or top paragraphs."""
    body = strip_yaml_frontmatter(report_md)
    if not body:
        return ""

    # Look for conclusion/summary section
    conclusion_pattern = re.compile(
        r"(?m)^#{1,3}\s+(?:\d+[\.\)]\s*)?(?:Заключение|Выводы|Итоги|Сводка|Conclusion|Summary|Key Findings|Выводы и рекомендации).*$"
    )
    m = conclusion_pattern.search(body)
    if m:
        start_pos = m.start()
        # Find next header of level 1-3 after this header
        next_header = re.compile(r"(?m)^#{1,3}\s+").search(body, m.end())
        if next_header:
            section_content = body[start_pos:next_header.start()].strip()
        else:
            section_content = body[start_pos:].strip()

        if len(section_content) >= 100:
            if len(section_content) > max_chars:
                return clip(section_content, max_chars)
            return section_content

    # Fallback: take leading text (excluding main document title if at the very start)
    lines = body.splitlines()
    filtered_lines = []
    seen_first_title = False
    for line in lines:
        if not seen_first_title and line.startswith("# "):
            seen_first_title = True
            continue
        filtered_lines.append(line)
    candidate = "\n".join(filtered_lines).strip()
    if not candidate:
        candidate = body

    if len(candidate) > max_chars:
        return clip(candidate, max_chars)
    return candidate


def markdown_to_telegram_html(text: str) -> str:
    """Convert Markdown to safe Telegram HTML subset."""
    if not text:
        return ""

    # Replace code blocks first to protect code content
    code_blocks: List[str] = []
    def save_code_block(match: re.Match) -> str:
        idx = len(code_blocks)
        content = match.group(2)
        escaped_content = html.escape(content.rstrip("\n"))
        code_blocks.append(f"<pre><code>{escaped_content}</code></pre>")
        return f"@@@CODE_BLOCK_{idx}@@@"

    text = re.sub(r"```([a-zA-Z0-9_\-\+]*)\n(.*?)```", save_code_block, text, flags=re.DOTALL)

    # Replace inline code
    inline_codes: List[str] = []
    def save_inline_code(match: re.Match) -> str:
        idx = len(inline_codes)
        content = match.group(1)
        escaped_content = html.escape(content)
        inline_codes.append(f"<code>{escaped_content}</code>")
        return f"@@@INLINE_CODE_{idx}@@@"

    text = re.sub(r"`([^`]+)`", save_inline_code, text)

    # Protect Markdown links [text](url)
    links: List[str] = []
    def save_link(match: re.Match) -> str:
        idx = len(links)
        link_text = html.escape(match.group(1))
        link_url = html.escape(match.group(2), quote=True)
        links.append(f'<a href="{link_url}">{link_text}</a>')
        return f"@@@LINK_{idx}@@@"

    text = re.sub(r"\[([^\]]+)\]\((https?://[^\)]+)\)", save_link, text)

    # Escape HTML special chars in remaining text
    text = html.escape(text)

    # Convert headers (# Header -> <b>Header</b>)
    text = re.sub(r"(?m)^#{1,6}\s+(.+)$", r"<b>\1</b>", text)

    # Convert bold (**text** or __text__)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"<b>\1</b>", text)

    # Convert italic (*text* or _text_) - only without spaces at inner boundaries (P30)
    text = re.sub(r"(?<!\*)\*(?!\s)([^\*\s\n](?:[^\*\n]*?[^\*\s\n])?)\*(?!\*)", r"<i>\1</i>", text)
    text = re.sub(r"(?<!\w)_(?!\s)([^_\s\n](?:[^_\n]*?[^_\s\n])?)_(?!\w)", r"<i>\1</i>", text)


    # Restore links
    for idx, link_html in enumerate(links):
        text = text.replace(f"@@@LINK_{idx}@@@", link_html)

    # Restore inline code
    for idx, code_html in enumerate(inline_codes):
        text = text.replace(f"@@@INLINE_CODE_{idx}@@@", code_html)

    # Restore code blocks
    for idx, block_html in enumerate(code_blocks):
        text = text.replace(f"@@@CODE_BLOCK_{idx}@@@", block_html)

    return text.strip()


def split_telegram_message(html_text: str, max_len: int = 4000) -> List[str]:
    """Split HTML text into chunks <= max_len without exceeding limits."""
    if len(html_text) <= max_len:
        return [html_text]

    chunks: List[str] = []
    current_chunk: List[str] = []
    current_len = 0

    paragraphs = html_text.split("\n\n")
    for p in paragraphs:
        p_len = len(p) + 2
        if current_len + p_len <= max_len:
            current_chunk.append(p)
            current_len += p_len
        else:
            if current_chunk:
                chunks.append("\n\n".join(current_chunk))
                current_chunk = []
                current_len = 0
            if len(p) > max_len:
                lines = p.split("\n")
                for line in lines:
                    line_len = len(line) + 1
                    if current_len + line_len <= max_len:
                        current_chunk.append(line)
                        current_len += line_len
                    else:
                        if current_chunk:
                            chunks.append("\n".join(current_chunk))
                            current_chunk = []
                            current_len = 0
                        chunks.append(line[:max_len])
            else:
                current_chunk.append(p)
                current_len = len(p)

    if current_chunk:
        chunks.append("\n\n".join(current_chunk))

    return chunks


def prepare_preview(report_md: str, max_chars: int = 3500) -> str:
    """Prepare a plain-text preview snippet from the report content."""
    body = strip_yaml_frontmatter(report_md)
    if len(body) <= max_chars:
        return body
    return body[:max_chars - 50] + "\n\n[Полный текст отчёта прикреплён в файле ниже...]"
