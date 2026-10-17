"""MP-11 / MP-21: the context the writer gets - source metadata in headers, newest version, fixed order, whole-chunk budget, dedup.

Installed into gpt_researcher/ by scripts/patch_server_utils.py (patch 17a) next to researchlab_source_meta.py, which is a
verbatim copy of telegram_bot/app/domain/source_meta.py (a test compares the texts). Pure functions on strings, no network.

Input: the raw context of a research (`Source: <url>\nTitle: ...\nContent: ...` blocks, as ContextCompressor prints them; the
first chunk of every sub-query after the first starts with a space, hence the leading whitespace in the header pattern).
Output: one text where the chunks of a URL sit under one header
    [n] Source: <url> | Tier: <tier> | Type: <type> [| Version: <v> [(old)]]
numbers n are run-wide (registry url -> n), and the statistics of what was cut.
"""

from __future__ import annotations

import os
import re
from typing import Any, Mapping, Optional
from urllib.parse import urlparse

try:  # inside the image the module sits next to its package siblings; the tests load it from scripts/core_ext
    from .researchlab_chunking import abrupt_end, take_counts
    from .researchlab_raw import take_fallbacks
    from .researchlab_source_meta import doc_key, is_old_marker, source_type, tier, version, version_key
except ImportError:  # pragma: no cover - exercised by the tests
    from researchlab_chunking import abrupt_end, take_counts
    from researchlab_raw import take_fallbacks
    from researchlab_source_meta import doc_key, is_old_marker, source_type, tier, version, version_key

MIN_PARAGRAPH = 40
MAILING_LIST_NOTE = " (proposal, may not be merged)"  # R-1.2 / 2.1-c: the model ignored a bare `mailing-list`
TYPE_NOTES = {"mailing-list": MAILING_LIST_NOTE, "article": " (may describe unmerged proposals)"}
WEAK_TYPES = ("mailing-list", "article")  # 2.1-c / R-2.1.1: proposals; IETF standards are not weak
# 2.2: archives of mailing lists that source_meta does not know (postgresql.org/message-id/..., google groups, sourceware inboxes, ...)
_MAIL_HOSTS = ("archives.postgresql.org", "groups.google.com", "public-inbox.org", "inbox.sourceware.org", "lkml.iu.edu", "yhbt.net",
               "lists.freebsd.org", "mail.python.org", "mailman.nginx.org")
_MAIL_PATH = re.compile(r"/(?:message-id|msgid|pipermail|hypermail|mailman/listinfo|archives?/(?:list|dev|users?|hackers|stable)[^/]*)/", re.I)
_MAIL_PG_PATH = re.compile(r"^/(?:message-id|list)/", re.I)

# 2.2: the release of a document named in its text ("Programmer's Guide, Release 2.0.0", "Release 2.0.0 April 24, 2015") when the URL has none
_TEXT_VERSION = (
    re.compile(r"\b(?:Guide|Manual|Documentation|Reference|Handbook)\s*,?\s+(?:Release|Version)\s+v?(\d+(?:\.\d+){1,3})\b"),
    re.compile(r"\bRelease\s+(\d+(?:\.\d+){1,3})\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},\s+\d{4}\b"),
)
# a copy of a product's manual on another host is judged by the cut of its product (the same cut as the official documentation)
_FAMILY_HINTS = (("dpdk", "https://doc.dpdk.org/guides/"), ("postgres", "https://www.postgresql.org/docs/"))
_LWN_ARTICLE = re.compile(r"^https?://(?:www\.)?lwn\.net/Articles/\d+", re.I)
STRONG_TYPES = ("docs", "source")
WEAK_PER_RUN = 1  # with docs / source on the topic: at most this many weak chunks in the whole run


class RunTypes(dict):
    """The run's type registry (url -> type) that also carries the run-level count of weak chunks sent to the writer."""

    weak_chunks = 0

TIER_RANK = {"primary": 1, "secondary": 2, "community": 3, "deny": 4}
HEADER_RE = re.compile(
    r"(?m)^[ \t]*(?:\[(\d+)\] )?Source: ([^\n]+?)((?: \| (?:Tier|Type|Version): [^|\n]*)*)[ \t]*\n(?=(?:Title|Content|Section):)"
)


# ---- MP-15: junk chunks (page furniture), rules tuned on evals/mp22_label_sheet.md --------------------------------------------

MIN_CONTENT_CHARS = 80
LISTING_MIN_LINES = 8
LISTING_NUMBER_SHARE = 0.35
LISTING_SEQ_SHARE = 0.27
LISTING_SEQ_MIN = 12
FRAGMENT_MIN_LINES = 15
FRAGMENT_SHORT_SHARE = 0.6
URL_LIST_MIN_URLS = 5
COMMENT_MIN = 2
_NUM_LINE = re.compile(r"^\s*\d{1,5}\s*(?:\||$)|^\s*\d{1,5}\s+\S")
_BARE = re.compile(r"^\s*\d{1,5}\s*$")
_DOXY = re.compile(r"\b(?:File|Class|Struct|Union|Namespace|Enum) Reference\b|\bMember List\b")
_SENTENCE = re.compile(r"[A-Z][^.!?]{50,}[.!?](?:\s|$)")  # a capital letter, 50+ chars: a sentence, not a signature or "Go to the source code of this file."
_POSTED = re.compile(r"Posted\s+[A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}")
_LINKTAG = re.compile(r"\[\s*Link\s*\]")
_CRUMB = re.compile(r"[\w.\-]{2,25}(?: [\w.\-]{1,25})? (?:>|/|»|›) [\w.\-]{2,25}(?: [\w.\-]{1,25})? (?:>|/|»|›) [\w.\-]{2,25}")
CRUMB_WINDOW = 120
_FOOTER_WORDS = ("Copyright", "Contact us", "Creators", "Advertise", "Developers", "Terms", "Privacy", "Press", "How YouTube works", "Test new features")
_URL = re.compile(r"https?://\S+")
_CHROME = re.compile(r"^(?:Skip to (?:main )?content|You signed (?:in|out)\b.*|Reload to refresh your session\.?|to refresh your session\.?|Reload|Toggle navigation|Home|Articles|Projects|Programming|Calculators|Contact|Menu|Search|Sign (?:in|up)|Log in|Subscribe|Share|Tweet|Previous|Next|Categories|Email:.*|Post (?:author|published|category):.*|Blog|About|Privacy(?: Policy)?|Terms.*|Cookies?.*|Copyright.*|\u00a9.*|Table of contents)\s*$", re.I)
CHROME_SHARE = 0.35
CHROME_MIN_LINES = 8
STUB_MAX_CHARS = 400
STUB_MIN_LINES = 8
STUB_AVG_LINE = 25

def _sequential_numbers(lines: list) -> int:
    """Bare-number lines that continue the previous one (+1 or +2): the line numbers of a code listing."""
    prev, count = None, 0
    for l in lines:
        if _BARE.match(l):
            n = int(l.strip())
            if prev is not None and n - prev in (1, 2):
                count += 1
            prev = n
    return count


def junk_reason(title: str, text: str) -> Optional[str]:
    """MP-15: why a chunk is page furniture and not content (None = keep). Rules and thresholds were tuned on the labelled chunks
    of evals/mp22_label_sheet.md (scripts/mp15_eval.py): fewer than half of the labelled junk is structural, the rest is off-topic text."""
    body = text.strip()
    if len(re.sub(r"\s+", " ", body)) < MIN_CONTENT_CHARS:
        return "empty"
    lines = [l for l in body.splitlines() if l.strip()]
    flat = " ".join(body.split())
    nums = sum(1 for l in lines if _BARE.match(l) or _NUM_LINE.match(l))
    if len(lines) >= LISTING_MIN_LINES and (nums / len(lines) >= LISTING_NUMBER_SHARE
                                             or (nums / len(lines) >= LISTING_SEQ_SHARE and _sequential_numbers(lines) >= LISTING_SEQ_MIN)):
        return "numbered_listing"
    chrome = sum(1 for l in lines if _CHROME.match(l.strip()))
    if len(lines) >= CHROME_MIN_LINES and chrome / len(lines) >= CHROME_SHARE:
        return "page_chrome"
    if len(flat) < STUB_MAX_CHARS and len(lines) >= STUB_MIN_LINES and len(flat) / len(lines) < STUB_AVG_LINE:
        return "page_stub"
    if _DOXY.search(title or "") or _DOXY.search(flat[:200]):
        if not _SENTENCE.search(flat):
            return "doxygen_reference"
    if len(_POSTED.findall(flat)) >= COMMENT_MIN or len(_LINKTAG.findall(flat)) >= COMMENT_MIN:
        return "comment_thread"
    if _CRUMB.search(flat[:CRUMB_WINDOW]) and not _SENTENCE.search(flat):
        return "breadcrumb_header"
    if sum(w in flat for w in _FOOTER_WORDS) >= 4:
        return "footer_boilerplate"
    if len(_URL.findall(flat)) >= URL_LIST_MIN_URLS and len(_SENTENCE.findall(flat)) <= 1:
        return "link_list"
    if len(lines) >= FRAGMENT_MIN_LINES:
        short = sum(1 for l in lines if len(l.split()) <= 2 and len(l) <= 14)
        if short / len(lines) >= FRAGMENT_SHORT_SHARE and len(_SENTENCE.findall(flat)) <= 1:
            return "fragmented_text"
    return None


_SUBTOPICS_CAP: dict[str, int] = {}


def take_subtopics_cap() -> dict[str, int]:
    """The before / after / cap of the last construct_subtopics call since the previous build ({} if none)."""
    out = dict(_SUBTOPICS_CAP)
    _SUBTOPICS_CAP.clear()
    return out


def cap_subtopics_context(data: Any, cap: Optional[int] = None) -> Any:
    """A1: the context of the construct_subtopics call is at most SUBTOPICS_CONTEXT_CHARS (default 40000; 0 = no ceiling). Whole chunks only
    (the text is cut at a chunk border, never inside a chunk); chunks of weak types (mailing-list, article) go behind the rest, so they are
    the first to be cut; the order of the other chunks is kept. A text without source headers is cut at the last line border."""
    if cap is None:
        try:
            cap = int(os.environ.get("SUBTOPICS_CONTEXT_CHARS", 40000))
        except ValueError:
            cap = 40000
    if not isinstance(data, str) or cap <= 0 or len(data) <= cap:
        return data
    preamble, chunks = parse_chunks(data)
    if chunks:
        def weak(c: dict[str, Any]) -> bool:
            url = c["url"]
            if not _is_web(url):
                return False
            return bool(_LWN_ARTICLE.match(url)) or source_type(url, _title_of(c["body"]), c["body"]) in WEAK_TYPES

        ordered = [c for c in chunks if not weak(c)] + [c for c in chunks if weak(c)]
        parts, used = [], len(preamble) + 1 if preamble else 0
        for c in ordered:
            piece = f"Source: {c['url']}\n{c['body']}\n"
            if parts and used + len(piece) > cap:
                break
            parts.append(piece)
            used += len(piece)
        text = ("\n".join([preamble] if preamble else []) + "\n" + "\n".join(parts)).strip("\n") + "\n"
    else:
        cut = data.rfind("\n", 0, cap)
        text = data[:cut if cut > 0 else cap]
    _SUBTOPICS_CAP.update({"before": len(data), "after": len(text), "cap": cap})
    return text


def coverage_rule(aspects: Any, conclusion: bool = False) -> str:
    """MP-31: the rule that makes the writer put a `## Coverage` table before `## Conclusion` ('' without a list of at least two aspects).
    conclusion=True: the text for the conclusion call of a detailed report, whose answer starts with the table and then the conclusion."""
    if not isinstance(aspects, (list, tuple)) or len([a for a in aspects if isinstance(a, str) and a.strip()]) < 2:
        return ""
    listing = "\n".join(f"{i}. {a.strip()}" for i, a in enumerate([a for a in aspects if isinstance(a, str) and a.strip()], 1))
    where = ('Start your answer with a section "## Coverage" and write the section "## Conclusion" after it.' if conclusion
             else 'Before the section "## Conclusion" write a section "## Coverage".')
    return (
        f"Coverage of the topic. {where} The Coverage section is a Markdown table with the columns Aspect | Status | Sources, "
        "one row for each of these aspects, each exactly once, in this order:\n"
        f"{listing}\n"
        "Status is one of: covered (the sources answer the aspect), partial (they answer a part of it), not in sources (they do not). "
        "Sources lists the [n] numbers of the sources that answer it, or a dash for not in sources. "
        "Judge only by the sources and the report text above; add no facts in this table."
    )


def is_mail_archive(url: str) -> bool:
    """A page of a mailing-list archive (2.2): the hosts and paths source_meta does not cover."""
    parsed = urlparse(url if "://" in url else "//" + url)
    host = (parsed.hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in _MAIL_HOSTS):
        return True
    if host == "postgresql.org" or host.endswith(".postgresql.org"):
        return bool(_MAIL_PG_PATH.match(parsed.path))
    return bool(_MAIL_PATH.search(parsed.path))


def text_version(text: str) -> Optional[str]:
    """The release number a document names for itself (first match), None if it names none."""
    best: Optional[tuple[int, str]] = None
    for rx in _TEXT_VERSION:
        m = rx.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), m.group(1))
    return best[1] if best else None


def family_old(url: str, ver: Optional[str]) -> bool:
    """A numeric version below the cut of the product named in the URL (DPDK < 17, PostgreSQL < 14) on a host that is not the product's own."""
    if not ver:
        return False
    low = url.lower()
    for word, official in _FAMILY_HINTS:
        if word in low:
            return is_old_marker(official, ver)
    return False


def budget_for(kind: str, budget_chars: int, subtopic_cap: int = 0) -> int:
    """2.1-d: the context of a detailed-report subtopic gets its own, lower ceiling (DETAILED_SUBTOPIC_CONTEXT_CHARS; 0 = none);
    the introduction, the conclusion and the other kinds keep the common budget."""
    if kind == "subtopic_report" and subtopic_cap > 0:
        return min(budget_chars, subtopic_cap) if budget_chars else subtopic_cap
    return budget_chars


def _is_web(url: str) -> bool:
    return url.startswith(("http://", "https://"))


def _norm(line: str) -> str:
    return " ".join(line.lower().split())


def parse_chunks(context: str) -> tuple[str, list[dict[str, Any]]]:
    """(preamble before the first header, chunks[{url, body, idx}])."""
    heads = list(HEADER_RE.finditer(context))
    if not heads:
        return context, []
    chunks = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(context)
        chunks.append({"url": m.group(2).strip(), "body": context[m.end():end].strip("\n").rstrip(), "idx": i})
    return context[:heads[0].start()].strip(), chunks


def _title_of(body: str) -> str:
    m = re.match(r"Title:([^\n]*)", body)
    return m.group(1).strip() if m else ""


def header_line(n: int, url: str, meta: Optional[Mapping[str, Any]]) -> str:
    if not meta:
        return f"[{n}] Source: {url}"
    parts = f"[{n}] Source: {url} | Tier: {meta['tier']} | Type: {meta['type']}"
    parts += TYPE_NOTES.get(meta["type"], "")
    if meta.get("version"):
        parts += f" | Version: {meta['version']}" + (" (old)" if meta.get("old") else "")
    return parts


def _stats_side(chunks: list[dict[str, Any]], chars: int) -> dict[str, int]:
    per_url: dict[str, int] = {}
    for c in chunks:
        per_url[c["url"]] = per_url.get(c["url"], 0) + 1
    return {"chunks": len(chunks), "urls": len(per_url), "chars": chars, "max_chunks_per_url": max(per_url.values(), default=0)}


def _count_paragraph_duplicates(chunks: list[dict[str, Any]]) -> int:
    seen: set[str] = set()
    dups = 0
    for c in chunks:
        for line in c["body"].splitlines():
            if line.startswith("Title:"):
                continue
            key = _norm(line)
            if len(key) >= MIN_PARAGRAPH:
                dups += key in seen
                seen.add(key)
    return dups


def build_context(context: Any, profile: Optional[Mapping[str, Any]], registry: dict[str, int], budget_chars: int,
                  max_per_source: int = 4, label: str = "", kind: str = "",
                  type_registry: Optional[dict[str, str]] = None) -> dict[str, Any]:
    """Returns {"text", "stats", "dropped_old_versions", "built"}; built=False when the context has no source headers (text = input).

    type_registry (url -> type) lives as long as the run: the type of a URL is decided once, from its title and the text of its
    chunks in the first context where it appears, and is the same in every later context of the run (R-1.1).
    """
    try:
        subtopic_cap = int(os.environ.get("DETAILED_SUBTOPIC_CONTEXT_CHARS", 0))
    except ValueError:
        subtopic_cap = 0
    budget_chars = budget_for(kind, budget_chars, subtopic_cap)
    if isinstance(context, (list, tuple)):
        context = "\n\n".join(str(c) for c in context if c)
    if not isinstance(context, str):
        return {"text": context, "stats": None, "dropped_old_versions": [], "built": False}
    preamble, chunks = parse_chunks(context)
    if not chunks:
        text = context[:budget_chars] if budget_chars and len(context) > budget_chars else context
        return {"text": text, "stats": None, "dropped_old_versions": [], "built": False}

    before = _stats_side(chunks, len(context))
    before["dup_paragraphs"] = _count_paragraph_duplicates(chunks)

    # per-URL metadata, decided once from the title and the text of all chunks of the page
    by_url: dict[str, list[dict[str, Any]]] = {}
    for c in chunks:
        by_url.setdefault(c["url"], []).append(c)
    meta: dict[str, dict[str, Any]] = {}
    for url, items in by_url.items():
        if not _is_web(url):
            # MP-61 / B5-4: a document (MP-60) is a primary source of its own type; its sections are sources of their own
            meta[url] = {"local": True, "doc_key": url, "version": None, "tier": "primary", "type": "document", "old": False}
            continue
        title = _title_of(items[0]["body"])
        ver = version(url, title)
        if ver is None:  # 2.2: the release named in the text of the page
            ver = text_version("\n".join(i["body"] for i in items))
        if type_registry is not None and url in type_registry:
            utype = type_registry[url]
        else:
            utype = source_type(url, title, "\n".join(i["body"] for i in items))
            if type_registry is not None:
                type_registry[url] = utype
        if is_mail_archive(url):  # 2.2: archives of mailing lists
            utype = "mailing-list"
        if _LWN_ARTICLE.match(url):  # R-2.1.1: LWN articles (776703, 879724) describe proposals as often as merged work
            utype = "article"
        meta[url] = {"local": False, "tier": tier(url, profile), "type": utype,
                     "version": ver, "old": is_old_marker(url, ver) or family_old(url, ver), "doc_key": doc_key(url)}

    def rank(url: str) -> int:
        return 0 if meta[url]["local"] else TIER_RANK[meta[url]["tier"]]

    # 1. only the newest version of a document (unversioned and latest/stable/current count as the newest)
    newest: dict[str, tuple] = {}
    for url, m in meta.items():
        if not m["local"]:
            newest[m["doc_key"]] = max(newest.get(m["doc_key"], (float("-inf"),)), version_key(m["version"]))
    kept_by_key: dict[str, str] = {}
    dropped_old: list[dict[str, Any]] = []
    stale_urls: set[str] = set()
    for url in sorted(meta, key=lambda u: (rank(u), u)):
        m = meta[url]
        if m["local"]:
            continue
        if version_key(m["version"]) == newest[m["doc_key"]]:
            kept_by_key.setdefault(m["doc_key"], url)
    for url, m in meta.items():
        # an explicit old marker (DPDK < 17, PostgreSQL < 14) goes out always (R-1.3); kept_url is null without a newer copy
        if not m["local"] and (m["old"] or version_key(m["version"]) < newest[m["doc_key"]]):
            stale_urls.add(url)
            dropped_old.append({"url": url, "version": m["version"], "kept_url": kept_by_key.get(m["doc_key"]) if kept_by_key.get(m["doc_key"]) != url else None})
    kept = [c for c in chunks if c["url"] not in stale_urls]
    dropped_old_chunks = len(chunks) - len(kept)

    # 2. fixed order: tier, newer version first, then URL and the position inside the page (no similarity is carried by the chunks)
    kept.sort(key=lambda c: (c["idx"],))
    # a local document keeps the order of its chunks (MP-60: best first by similarity), the web sources are sorted by URL
    kept.sort(key=lambda c: "" if meta[c["url"]]["local"] else c["url"])
    kept.sort(key=lambda c: version_key(meta[c["url"]]["version"]), reverse=True)
    kept.sort(key=lambda c: rank(c["url"]))

    # 3. identical chunk text once
    seen_text: set[str] = set()
    unique = []
    for c in kept:
        key = _norm(c["body"])
        if key in seen_text:
            continue
        seen_text.add(key)
        unique.append(c)
    dup_chunks = len(kept) - len(unique)

    # 4. at most K chunks per web URL (in page order); a local document (MP-60) is one source whose chunks were already chosen by
    # their embeddings, so K does not cut it (the budget of step 6 still does)
    per_url_count: dict[str, int] = {}
    limited = []
    for c in unique:
        per_url_count[c["url"]] = per_url_count.get(c["url"], 0) + 1
        if not max_per_source or meta.get(c["url"], {}).get("local") or per_url_count[c["url"]] <= max_per_source:
            limited.append(c)
    dropped_k = len(unique) - len(limited)

    # 5. repeated paragraphs (>= 40 chars, normalised): the second and later copies are cut; a chunk left empty goes
    seen_par: set[str] = set()
    cut_pars = cut_par_chars = 0
    cleaned = []
    for c in limited:
        out_lines = []
        for line in c["body"].splitlines():
            key = _norm(line)
            if not line.startswith("Title:") and len(key) >= MIN_PARAGRAPH:
                if key in seen_par:
                    cut_pars += 1
                    cut_par_chars += len(line)
                    continue
                seen_par.add(key)
            out_lines.append(line)
        body = "\n".join(out_lines).strip("\n")
        if len(re.sub(r"(?m)^(?:Title|Content|Section):", "", body).strip()) >= MIN_PARAGRAPH:
            cleaned.append({**c, "body": body})
    dropped_empty = len(limited) - len(cleaned)

    # 5b. MP-15: chunks that are page furniture (line-number listings, page chrome, doxygen signatures, comment threads, stubs)
    junk_by_rule: dict[str, int] = {}
    junk_urls: list[dict[str, str]] = []
    flagged_primary: list[dict[str, str]] = []
    useful = []
    for c in cleaned:
        body_text = c["body"].split("\nContent:", 1)[1] if "\nContent:" in c["body"] else c["body"]
        reason = None if meta[c["url"]]["local"] else junk_reason(_title_of(c["body"]), body_text)
        if reason and meta[c["url"]]["tier"] == "primary":  # 2.1-a: a primary chunk stays, flagged
            flagged_primary.append({"url": c["url"], "rule": reason})
            useful.append({**c, "junk_reason": reason})
        elif reason:
            junk_by_rule[reason] = junk_by_rule.get(reason, 0) + 1
            junk_urls.append({"url": c["url"], "tier": meta[c["url"]]["tier"], "rule": reason})
        else:
            useful.append(c)
    if not useful:  # never hand the writer an empty context because of the filter
        useful, junk_by_rule, junk_urls, flagged_primary = cleaned, {}, [], []
    dropped_junk = len(cleaned) - len(useful)
    cleaned = useful

    # 5c. 2.1-c: proposals (mailing-list) go last in the budget; with docs / source on the topic, at most WEAK_PER_RUN in the run
    is_weak = lambda c: meta[c["url"]]["type"] in WEAK_TYPES  # noqa: E731
    cleaned = [c for c in cleaned if not is_weak(c)] + [c for c in cleaned if is_weak(c)]
    has_strong = any(meta[c["url"]]["type"] in STRONG_TYPES for c in cleaned)
    weak_before = getattr(type_registry, "weak_chunks", 0)
    weak_taken = dropped_weak = 0

    # 6. whole chunks up to the budget (a header is paid once per URL, chunks of a URL are joined by a newline)
    selected: list[dict[str, Any]] = []
    used = 0
    header_for_len = lambda u: len(header_line(10 ** 4, u, None if meta[u]["local"] else meta[u])) + 1  # noqa: E731
    seen_urls: set[str] = set()
    over_budget = 0
    for i, c in enumerate(cleaned):
        if is_weak(c) and has_strong and weak_before + weak_taken >= WEAK_PER_RUN:
            dropped_weak += 1
            continue
        cost = len(c["body"]) + 1 + (0 if c["url"] in seen_urls else header_for_len(c["url"]) + 2)
        if selected and budget_chars and used + cost > budget_chars:
            over_budget = len(cleaned) - i
            break
        selected.append(c)
        seen_urls.add(c["url"])
        used += cost
        weak_taken += is_weak(c)
    if isinstance(type_registry, RunTypes):
        type_registry.weak_chunks = weak_before + weak_taken

    # 7. group by URL in order of first appearance and number
    order: list[str] = []
    groups: dict[str, list[str]] = {}
    for c in selected:
        if c["url"] not in groups:
            order.append(c["url"])
            groups[c["url"]] = []
        groups[c["url"]].append(c["body"])
    parts = [preamble] if preamble else []
    for url in order:
        n = registry.setdefault(url, len(registry) + 1)
        parts.append(header_line(n, url, meta[url]) + "\n" + "\n".join(groups[url]))
    text = "\n\n".join(parts)

    after = _stats_side(selected, len(text))
    after["dup_paragraphs"] = _count_paragraph_duplicates(selected)
    for side, items in ((before, chunks), (after, selected)):
        side["abrupt_ends"] = sum(abrupt_end(c["body"]) for c in items)
        side["abrupt_end_share"] = round(side["abrupt_ends"] / len(items), 3) if items else 0.0
    cuts = take_counts()
    stats = {
        "label": label, "kind": kind, "budget_chars": budget_chars, "max_chunks_per_source": max_per_source,
        "before": before, "after": after,
        "dropped": {"old_versions": dropped_old_chunks, "duplicate_chunks": dup_chunks, "per_source_limit": dropped_k,
                    "duplicate_paragraphs": cut_pars, "empty_after_dedup": dropped_empty, "junk": dropped_junk, "weak_limit": dropped_weak, "budget": over_budget},
        "junk_by_rule": junk_by_rule,
        "junk_urls": junk_urls,
        "junk_flagged_primary": flagged_primary,
        "weak_chunks": {"in_context": weak_taken, "run_total": weak_before + weak_taken, "has_docs_or_source": has_strong},
        "chunks_hard_cut": cuts["hard_cut"], "blocks_split": cuts["blocks_split"],
        "chunk_cuts": cuts["cuts"], "cuts_inside_sentence": cuts["cuts_inside_sentence"],
        "cuts_inside_sentence_share": round(cuts["cuts_inside_sentence"] / cuts["cuts"], 3) if cuts["cuts"] else 0.0,
        "subtopics_context_chars": take_subtopics_cap() or None,
        "raw_fallback": take_fallbacks(),  # since the previous build in this process
        "duplicate_paragraph_chars": cut_par_chars,
    }
    return {"text": text, "stats": stats, "dropped_old_versions": dropped_old, "built": True}
