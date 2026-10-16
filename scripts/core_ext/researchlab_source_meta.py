"""Source metadata (wave 2, PW-0.2): tier, type, version and document key of a source from its URL and title.

Pure functions on strings, no network and no imports from the bot: phase 1 puts a copy into the core patch (the same way
as degenerate_cut) with a test that compares the texts. A profile is a plain mapping with the optional keys
`primary_domains`, `secondary_domains` and `deny_domains` (what `get_profile()` returns).

  tier(url, profile)      primary | secondary | community | deny
  source_type(url, title) docs | source | mailing-list | forum | blog | other
  version(url, title)     "1.7", "21.02", "latest", "Rev 19", "2020" or None
  doc_key(url)            host + path without the version marker: the same document in different versions has one key
                          (dpdk.readthedocs.*/en/<v>/<path> and doc.dpdk.org/guides/<path> share it)
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional
from urllib.parse import unquote, urlparse

TIERS = ("primary", "secondary", "community", "deny")
TYPES = ("docs", "source", "mailing-list", "forum", "blog", "other")

# Versions older than this are an explicit "old marker" (a family has a known cut): the ring watermark API of DPDK was
# removed in 17.05 (wave 0 review G7), so every DPDK document below 17.x (api-1.7, 16.04) is stale on its own.
# PostgreSQL: the supported majors at 2026-10 are 14-18, documentation below 14 is stale (wave 1 errors of E6 came from old values).
OLD_BEFORE = {"dpdk": 17, "postgresql": 14}


# ---- host helpers ----------------------------------------------------------------------------------------------------


def host_of(url: str) -> str:
    """Lower-case host without port and a leading `www.`."""
    raw = (url or "").strip()
    if "://" not in raw:
        raw = "//" + raw
    host = (urlparse(raw).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def host_matches(host: str, pattern: str) -> bool:
    """The host equals the pattern or is its subdomain; `name.*` matches only `name.<suffix>` (and www.), no subdomains."""
    pattern = pattern.strip().lower()
    if not host or not pattern:
        return False
    if pattern.endswith(".*"):
        return re.search(r"^(?:www\.)?" + re.escape(pattern[:-2]) + r"(?:\.[a-z]{2,3}){1,2}$", host) is not None
    return host == pattern or host.endswith("." + pattern)


def _matches_any(host: str, patterns: Any) -> bool:
    return any(host_matches(host, p) for p in (patterns or []))


# ---- type --------------------------------------------------------------------------------------------------------------

_MAILING_HOSTS = ("lore.kernel.org", "lkml.org", "marc.info", "spinics.net", "narkive.com", "mail-archive.com",
                  "mailman.nginx.org", "lkml.indiana.edu")
_MAILING_PREFIXES = ("lists.", "mails.", "mailman.", "mailing.", "ml.")
_LWN_PROPOSAL = re.compile(r"\bRFC\b|\bpatch(?:es| set)?\b|\bproposals?\b|\[PATCH", re.I)
_LWN_PROPOSAL_STRICT = re.compile(r"\bRFC\b|\bpatch set\b|\[PATCH|\bproposals?\b")  # for body text: fewer false hits

_FORUM_HOSTS = ("stackoverflow.com", "stackexchange.com", "superuser.com", "serverfault.com", "reddit.com", "csdn.net",
                "quora.com", "community.st.com", "users.rust-lang.org", "discuss.python.org", "forums.raspberrypi.com",
                "esp32.com", "e2e.ti.com", "community.nxp.com", "community.arm.com", "community.microchip.com")
_FORUM_PREFIXES = ("forum.", "forums.", "discuss.", "community.", "answers.", "ask.", "bbs.")

_SOURCE_HOSTS = ("git.kernel.org", "elixir.bootlin.com", "codebrowser.dev", "raw.githubusercontent.com",
                 "sourcegraph.com", "cs.android.com", "android.googlesource.com", "chromium.googlesource.com")
_FORGE_SOURCE = re.compile(r"^/[^/]+/[^/]+/(?:-/)?(?:blob|tree|raw)/")

_DOCS_PREFIXES = ("docs.", "doc.", "man.", "manpages.", "developer.", "developers.", "reference.", "manual.")
_DOCS_HOSTS = ("man7.org", "postgresql.org", "kernel.org", "readthedocs.io", "readthedocs.org", "docs.rs", "curl.se",
               "sqlite.org", "gnu.org", "raft.github.io", "python.org", "nodejs.org")
_DOCS_PATH = re.compile(r"/(?:docs?|documentation|manual|man-pages|man\d|reference|resource/en/(?:reference_manual|"
                        r"datasheet|errata|programming_manual|application_note|user_manual))(?:/|$)", re.I)
_DOCS_TITLE = re.compile(r"\bdocumentation\b|reference manual|manual page|\bdatasheet\b|\bRM\d{4}\b", re.I)

_BLOG_HOSTS = ("dev.to", "medium.com", "hashnode.dev", "substack.com", "hackernoon.com", "blogspot.com",
               "wordpress.com", "github.io", "gitlab.io", "netlify.app", "vercel.app", "ghost.io", "bearblog.dev")
_BLOG_PREFIXES = ("blog.", "blogs.")
_BLOG_PATH = re.compile(r"/(?:blog|blogs|posts?|articles?|p)/", re.I)


def _is_mailing_list(host: str, url: str, title: str, text: str) -> bool:
    if _matches_any(host, _MAILING_HOSTS) or host.startswith(_MAILING_PREFIXES):
        return True
    if "/pipermail/" in url or "/hypermail/" in url:
        return True
    if re.search(r"\[(?:dpdk-dev|linux-[a-z-]+|PATCH|RFC)", title or "", re.I):
        return True
    if host_matches(host, "lwn.net"):
        if _LWN_PROPOSAL.search(title or ""):
            return True
        return bool(text) and _LWN_PROPOSAL_STRICT.search(text) is not None
    return False


def _is_forum(host: str, url: str) -> bool:
    if _matches_any(host, _FORUM_HOSTS) or host.startswith(_FORUM_PREFIXES):
        return True
    return re.search(r"/(?:forum|forums|questions|discussions?)/", urlparse(url if "://" in url else "//" + url).path, re.I) is not None


def source_type(url: str, title: str = "", text: str = "") -> str:
    """docs | source | mailing-list | forum | blog | other. `text` (optional) is the page text, used only for LWN."""
    host = host_of(url)
    if not host:
        return "other"
    path = urlparse(url if "://" in url else "//" + url).path
    if _is_mailing_list(host, url, title, text):
        return "mailing-list"
    if _is_forum(host, url):
        return "forum"
    if host in _SOURCE_HOSTS or _matches_any(host, _SOURCE_HOSTS):
        return "source"
    if host_matches(host, "github.com") or host_matches(host, "gitlab.com") or host_matches(host, "bitbucket.org"):
        return "source" if _FORGE_SOURCE.search(path) else "other"
    if host_matches(host, "lwn.net"):
        return "other"
    if host == "kernel.org" and not path.startswith("/doc"):
        return "other"
    if host_matches(host, "raft.github.io"):
        return "docs"
    if host_matches(host, "st.com") and ("/resource/" in path or path.lower().endswith(".pdf")):
        return "docs"
    if host.startswith(_DOCS_PREFIXES) or _matches_any(host, _DOCS_HOSTS):
        if host_matches(host, "postgresql.org") and not path.startswith(("/docs", "/doc")):
            return "other"
        return "docs"
    if _DOCS_PATH.search(path) or _DOCS_TITLE.search(title or ""):
        return "docs"
    if _matches_any(host, _BLOG_HOSTS) or host.startswith(_BLOG_PREFIXES) or _BLOG_PATH.search(path):
        return "blog"
    return "other"


# ---- tier --------------------------------------------------------------------------------------------------------------


def tier(url: str, profile: Optional[Mapping[str, Any]] = None) -> str:
    """deny (stop list) > community (forums, even on a vendor domain) > primary > secondary > community."""
    profile = profile or {}
    host = host_of(url)
    if _matches_any(host, profile.get("deny_domains")):
        return "deny"
    if _is_forum(host, url):
        return "community"
    if _matches_any(host, profile.get("primary_domains")):
        return "primary"
    if _matches_any(host, profile.get("secondary_domains")):
        return "secondary"
    return "community"


# ---- version -----------------------------------------------------------------------------------------------------------

_NUM = r"\d+(?:\.\d+)*"
_URL_VERSION = (
    re.compile(r"/(?:api|guides)-(" + _NUM + r")(?=/|$)"),                    # doc.dpdk.org/api-1.7/, /guides-21.02/
    re.compile(r"/en/v?(\d+(?:\.\d+)+)(?=/|$)"),                               # dpdk.readthedocs.org/en/v16.04/
    re.compile(r"/doc/html/v(\d+(?:\.\d+)+)(?=/|$)"),                          # kernel.org/doc/html/v5.6/
    re.compile(r"/docs?/(\d+(?:\.\d+)?)(?=/|$)"),                              # postgresql.org/docs/8.1/
    re.compile(r"/v(\d+(?:\.\d+)+)(?=/|$)"),                                   # /v2.4/
    re.compile(r"/((?!0\d)\d+\.\d+(?:\.\d+)*)(?=/|$)"),                        # /2.4/ (not a hypermail 0902.0 folder)
)
_URL_WORD_VERSION = re.compile(r"/(latest|stable|current|devel)(?=/|$)", re.I)
_TITLE_REV = (
    re.compile(r"\bRM\d{4}\b[^\n]{0,40}?\bRev(?:ision)?\.?\s*(\d+)", re.I),
    re.compile(r"\bRev(?:ision)?\.?\s*(\d+)\b", re.I),
)
_TITLE_VERSION = (
    re.compile(r"(" + _NUM + r"(?:-rc\d+)?)\s+documentation", re.I),
    re.compile(r"\bDocumentation:\s*(\d+(?:\.\d+)?)\s*:", re.I),
    re.compile(r"(?<![\w.])v(\d+\.\d+(?:\.\d+)*)\b"),
)
_URL_YEAR = (
    re.compile(r"/((?:19|20)\d{2})(?=/\d{2}/|/\d{2}-)"),                       # /2020/08/24/
    re.compile(r"/((?:19|20)\d{2})-(?:January|February|March|April|May|June|July|August|September|October|November|December)(?=/)"),
    re.compile(r"/((?:19|20)\d{2})(?=/)"),                                     # /2018/
)


def version(url: str, title: str = "") -> Optional[str]:
    """Version marker of the document: from the URL first, then from the title, then a year in the path."""
    path = urlparse(url if "://" in url else "//" + url).path
    for rx in _URL_VERSION:
        m = rx.search(path)
        if m:
            return m.group(1)
    m = _URL_WORD_VERSION.search(path)
    if m:
        return m.group(1).lower()
    for rx in _TITLE_REV:
        m = rx.search(title or "")
        if m:
            return f"Rev {m.group(1)}"
    for rx in _TITLE_VERSION:
        m = rx.search(title or "")
        if m:
            return m.group(1)
    for rx in _URL_YEAR:
        m = rx.search(path)
        if m:
            return m.group(1)
    return None


_OPEN_ENDED = {"latest", "stable", "current", "devel"}


def version_key(ver: Optional[str]) -> tuple:
    """Sort key: unversioned and latest/stable/current beat any number; numbers compare as tuples."""
    if ver is None or ver.lower() in _OPEN_ENDED:
        return (float("inf"),)
    nums = re.findall(r"\d+", ver)
    return tuple(int(n) for n in nums) or (float("inf"),)


def is_old_marker(url: str, ver: Optional[str]) -> bool:
    """Explicit old marker (OLD_BEFORE): a numeric version below the cut of its family."""
    if ver is None or ver.lower() in _OPEN_ENDED or ver.startswith("Rev"):
        return False
    host = host_of(url)
    key = version_key(ver)
    if len(key) == 0 or key[0] == float("inf"):
        return False
    if host_matches(host, "dpdk.org") or "dpdk" in host:
        return key[0] < OLD_BEFORE["dpdk"]
    if host_matches(host, "postgresql.org"):
        return key[0] < OLD_BEFORE["postgresql"]
    return False


# ---- document key ------------------------------------------------------------------------------------------------------

_VERSION_SEGMENT = re.compile(r"^(?:v?\d+(?:\.\d+)+|latest|stable|current|devel)$", re.I)
_PREFIXED_VERSION = re.compile(r"^(api|guides)-" + _NUM + r"$")
_PG_VERSION_SEGMENT = re.compile(r"^\d+(?:\.\d+)?$")


def doc_key(url: str) -> str:
    """Host + path with version segments removed; query and fragment dropped. api-1.7/x.html == api/x.html."""
    raw = (url or "").strip()
    parsed = urlparse(raw if "://" in raw else "//" + raw)
    host = host_of(raw)
    segments = [unquote(s) for s in parsed.path.split("/") if s]
    if host_matches(host, "kernel.org") and segments[:2] == ["doc", "html"]:
        host, segments = "docs.kernel.org", segments[2:]
    host = re.sub(r"^(.+)\.readthedocs\.(?:org|io)$", r"\1.readthedocs", host)
    dpdk_guides = host == "dpdk.readthedocs"  # the same guide as doc.dpdk.org/guides/<path> (R-1.3)
    out: list[str] = []
    for i, seg in enumerate(segments):
        m = _PREFIXED_VERSION.match(seg)
        if m:
            out.append(m.group(1))
            continue
        if _VERSION_SEGMENT.match(seg):
            if out and out[-1] == "en" and host.endswith(".readthedocs"):
                out.pop()
            continue
        if _PG_VERSION_SEGMENT.match(seg) and out and out[-1] in ("docs", "doc") and host_matches(host, "postgresql.org"):
            continue
        out.append(seg)
    if out and out[-1] in ("index.html", "index.htm"):
        out.pop()
    if dpdk_guides:
        host, out = "doc.dpdk.org", ["guides"] + out
    return host + "/" + "/".join(out)
