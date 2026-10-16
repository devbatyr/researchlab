"""MP-15: text of a web page for the writer - headings as `#` lines, page furniture cut, repeated menu lines once.

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 20a); the patched BeautifulSoupScraper calls
`soup_to_text` instead of `get_text(strip=True, separator="\n")`, which put every inline tag on a line of its own and lost the
headings (the chunks of a long page carried no section name). Also here: `pdf_to_text` for the PDF scraper (patch 20c).
"""

from __future__ import annotations

import re
from typing import Any, Optional

from bs4 import BeautifulSoup, NavigableString, Tag  # type: ignore[import-not-found]

DROP_TAGS = ("script", "style", "noscript", "template", "svg", "iframe", "aside", "footer", "header", "nav", "menu", "form", "button", "dialog")
DROP_ROLES = ("navigation", "banner", "contentinfo", "complementary", "search")
DROP_CLASS_ID = re.compile(r"(?:^|[-_ ])(?:cookie|cookies|consent|gdpr|breadcrumbs?|sidebar|skip-?link|skiplink|navbar|nav|menu|footer|newsletter)(?:$|[-_ ])", re.I)
BLOCK_TAGS = ("p", "div", "li", "ul", "ol", "tr", "table", "section", "article", "pre", "blockquote", "dt", "dd", "dl", "figure",
              "figcaption", "details", "summary", "main", "h5", "h6", "address", "hr", "thead", "tbody", "caption")
CELL_TAGS = ("td", "th")
HEADINGS = {"h1": "#", "h2": "##", "h3": "###", "h4": "####"}
MENU_MIN_REPEATS = 3
MENU_MAX_CHARS = 40
MENU_MAX_WORDS = 4
_CODE_CHARS = re.compile(r"[(){}\[\];=<>*&_/\\:#]")


def _tag_attrs(tag: Tag) -> str:
    attrs = getattr(tag, "attrs", None)
    if attrs is None:  # a tag removed with its parent
        return ""
    classes = attrs.get("class") or []
    return " ".join(list(classes) + [attrs.get("id") or ""])


def remove_furniture(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    for tag in soup.find_all(True):
        attrs = getattr(tag, "attrs", None)
        if attrs is None:
            continue
        role = (attrs.get("role") or "").lower()
        if role in DROP_ROLES or (_tag_attrs(tag) and DROP_CLASS_ID.search(_tag_attrs(tag))):
            if tag.name not in ("html", "body", "main", "article"):
                tag.decompose()


def drop_repeated_menu_lines(lines: list[str]) -> list[str]:
    """A short plain line (no code characters, no heading) that occurs three or more times is a menu item: keep the first copy only."""
    counts: dict[str, int] = {}
    for ln in lines:
        counts[ln] = counts.get(ln, 0) + 1
    seen: set[str] = set()
    out = []
    for ln in lines:
        menu = (counts[ln] >= MENU_MIN_REPEATS and len(ln) <= MENU_MAX_CHARS and len(ln.split()) <= MENU_MAX_WORDS
                and not ln.startswith("#") and not _CODE_CHARS.search(ln))
        if menu:
            if ln in seen:
                continue
            seen.add(ln)
        out.append(ln)
    return out


def soup_to_text(soup: BeautifulSoup) -> str:
    """Text of a (cleaned) page: `# heading` lines for h1-h4, one line per block, table cells joined by ` | `."""
    remove_furniture(soup)
    for h in soup.find_all(list(HEADINGS)):
        text = " ".join(h.get_text(" ").split())
        if text:
            h.replace_with(NavigableString(f"\n\n{HEADINGS[h.name]} {text}\n\n"))
        else:
            h.decompose()
    for br in soup.find_all("br"):
        br.replace_with(NavigableString("\n"))
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_before(NavigableString("\n"))
        tag.insert_after(NavigableString("\n"))
    for tag in soup.find_all(CELL_TAGS):
        tag.insert_after(NavigableString(" | "))
    raw = (soup.body or soup).get_text("")  # not <head>: the title is read separately
    lines = []
    for ln in raw.splitlines():
        ln = " ".join(ln.split()).strip(" |")
        if ln:
            lines.append(ln)
    return "\n".join(drop_repeated_menu_lines(lines))


def pdf_to_text(pages: list[str], title: str = "", max_pages: int = 60, max_chars: int = 150000) -> tuple[str, list, str]:
    """PDF pages -> (text with `# Page N` lines, [], title) in the shape the Scraper expects; capped so that the embedding
    pass over its 1000-character chunks stays short (the first `max_pages` pages, at most `max_chars` characters)."""
    parts: list[str] = []
    total = 0
    for i, page in enumerate(pages[:max_pages], 1):
        text = (page or "").strip()
        if not text:
            continue
        piece = f"# Page {i}\n{text}"
        if total + len(piece) > max_chars:
            parts.append(piece[: max_chars - total])
            break
        parts.append(piece)
        total += len(piece) + 1
    return "\n".join(parts), [], title or ""
