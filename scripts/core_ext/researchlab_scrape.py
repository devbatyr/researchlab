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
# a class token is furniture only when it is one of these words (or starts with cookie / consent / gdpr / breadcrumb); a substring match
# removed the whole page of RTD / WordPress themes (`wy-nav-content-wrap`, `content-has-sidebar`, `for_sidebar`)
FURNITURE_TOKENS = {"cookie", "cookies", "consent", "gdpr", "breadcrumb", "breadcrumbs", "sidebar", "skip-link", "skiplink", "navbar", "nav", "menu",
                    "footer", "newsletter"}
FURNITURE_PREFIXES = ("cookie-", "cookies-", "cookie_", "consent-", "gdpr-", "breadcrumb-", "breadcrumbs-", "cc-window", "cmp-")
MAX_FURNITURE_SHARE = 0.4  # an element holding more than this share of the page text is a wrapper of the content, never furniture
BLOCK_TAGS = ("p", "div", "li", "ul", "ol", "tr", "table", "section", "article", "pre", "blockquote", "dt", "dd", "dl", "figure",
              "figcaption", "details", "summary", "main", "h5", "h6", "address", "hr", "thead", "tbody", "caption")
CELL_TAGS = ("td", "th")
HEADINGS = {"h1": "#", "h2": "##", "h3": "###", "h4": "####"}
MENU_MIN_REPEATS = 3
MENU_MAX_CHARS = 40
MENU_MAX_WORDS = 4
_CODE_CHARS = re.compile(r"[(){}\[\];=<>*&_/\\:#]")


def _is_furniture_attr(tag: Tag) -> bool:
    attrs = getattr(tag, "attrs", None)
    if attrs is None:
        return False
    if (attrs.get("role") or "").lower() in DROP_ROLES:
        return True
    tokens = [t.lower() for t in list(attrs.get("class") or []) + [attrs.get("id") or ""] if t]
    return any(t in FURNITURE_TOKENS or t.startswith(FURNITURE_PREFIXES) for t in tokens)


def remove_furniture(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    total = len((soup.body or soup).get_text())
    for tag in soup.find_all(True):
        if getattr(tag, "attrs", None) is None or tag.name in ("html", "body", "main", "article"):
            continue
        if _is_furniture_attr(tag) and len(tag.get_text()) <= MAX_FURNITURE_SHARE * total:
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


class PdfDownloadTimeout(Exception):
    """The PDF did not arrive within the total limit (a host that accepts the connection and does not answer, or trickles)."""


def download_pdf(get, url: str, dest, max_bytes: int, total_s: float = 25.0, connect_s: float = 5.0, read_s: float = 15.0, clock=None) -> int:
    """R-5.1: write the PDF at `url` to the open file `dest` and return its size. connect <= 5 s, read <= 15 s per wait, and the whole
    download at most `total_s` (PDF_TIMEOUT_S): a silent host cannot hold the collecting stage for more than that."""
    import time

    clock = clock or time.monotonic
    started = clock()
    response = get(url, timeout=(min(connect_s, total_s), min(read_s, total_s)), stream=True)
    response.raise_for_status()
    size = 0
    for chunk in response.iter_content(chunk_size=8192):
        if clock() - started > total_s:
            raise PdfDownloadTimeout(f"PDF download exceeded {total_s:g} s: {url}")
        size += len(chunk)
        if size > max_bytes:
            raise ValueError(f"PDF is larger than {max_bytes} bytes")
        dest.write(chunk)
    if clock() - started > total_s:
        raise PdfDownloadTimeout(f"PDF download exceeded {total_s:g} s: {url}")
    return size
