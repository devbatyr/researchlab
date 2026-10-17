#!/usr/bin/env python3
"""2.1-b / 2.1-c offline check (no network, no search API): chunk ends and mailing-list placement in the contexts of saved runs.

  before   the chunks of the writer contexts of a run folder (trace.json), as the old splitter (1000 characters, overlap 100) cut them:
           share of chunks that end on none of `. ! ? : ) » " \\` |` and not at the end of a table / list / code block; chunks and
           place (order number of the source) of every mailing-list source.
  after    only for runs with a recording (outputs/search_cache/<run_id>/pages): the pages are turned into text (researchlab_scrape),
           split by researchlab_chunking, and the new chunks that cover the text of the old selected chunks are taken as the
           selection (the embedding filter is not re-run: that is a simulation); the context is built by researchlab_context.
           PDF pages are not in the recording and stay out of the "after" side.

  docker run --rm -v $PWD:/w -e PYTHONPATH=/usr/src/app -w /w --entrypoint python localhost:5000/researchlab/gpt-researcher:0.3.20 \\
      scripts/chunking_eval.py RUN_DIR [RUN_DIR ...]
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "core_ext"))
sys.path.insert(0, str(ROOT / "telegram_bot"))

import researchlab_chunking as ck  # noqa: E402
import researchlab_context as rc  # noqa: E402
from app.domain.context_analysis import parse_chunks  # noqa: E402
from app.domain.profiles import get_profile  # noqa: E402


def _ws(t: str) -> str:
    return " ".join(t.split())


def _page_texts(cache: Path, url: str) -> list[str]:
    """The page as the run saw it (the old bs text: the recordings of wave 2 are older than the MP-15 scraper), then the new text."""
    f = cache / "pages" / (hashlib.md5(url.encode()).hexdigest() + ".json")
    if not f.exists():
        return []
    from bs4 import BeautifulSoup
    from gpt_researcher.scraper.utils import clean_soup, get_text_from_soup
    from researchlab_scrape import soup_to_text

    html = base64.b64decode(json.loads(f.read_text())["content_b64"]).decode("utf-8", "replace")
    return [get_text_from_soup(clean_soup(BeautifulSoup(html, "lxml"))), soup_to_text(clean_soup(BeautifulSoup(html, "lxml")))]


def _tiers(profile):
    return {k: profile[k] for k in ("primary_domains", "secondary_domains", "deny_domains")}


def _lwn(chunks):
    order = list(dict.fromkeys(c["url"] for c in chunks))
    return [(order.index(u) + 1, len(order), sum(1 for c in chunks if c["url"] == u), u) for u in order if "lwn.net" in u]


def run(path: Path) -> dict:
    trace = json.loads((path / "trace.json").read_text())
    content = trace["content"]
    rid = path.name.rsplit("_", 1)[-1]
    fm = re.match(r"^---\n(.*?)\n---\n", (path / "report.md").read_text(), re.S)
    pid = (re.search(r"(?m)^profile:\s*\"?(\w+)", fm.group(1)) if fm else None)
    profile = get_profile(pid.group(1) if pid else "systems")
    ctxs = content.get("context") or []
    ctxs = [ctxs] if isinstance(ctxs, str) else list(ctxs)
    old = [c for ctx in ctxs for c in parse_chunks(ctx)]
    res = {"run": rid, "profile": profile.get("id", "?"), "chunks_before": len(old),
           "abrupt_before": sum(ck.abrupt_end(c["text"]) for c in old), "lwn_before": _lwn(old)}
    raw_old = "\n".join(f"Source: {c['url']}\nTitle: {c['title']}\nContent: {c['text']}\n" for c in old)
    built_old = rc.build_context(raw_old, _tiers(profile), {}, 49152, 4, "sim-old", "research_report", rc.RunTypes())
    old_in = parse_chunks(built_old["text"]) if built_old["built"] else []
    res.update({"chunks_before_same_builder": len(old_in), "abrupt_before_same_builder": sum(ck.abrupt_end(c["text"]) for c in old_in),
                "lwn_before_same_builder": _lwn(old_in), "weak_before_same_builder": built_old["stats"]["weak_chunks"],
                "dropped_before_same_builder": built_old["stats"]["dropped"], "lwn_junk_before_same_builder": [j for j in built_old["stats"]["junk_urls"] if "lwn.net" in j["url"]]})
    cache = ROOT / "outputs" / "search_cache" / rid
    if not (cache / "pages").is_dir():
        return res
    pages: dict[str, list[str]] = {}
    new_selected, missing = [], 0
    for c in old:
        url = c["url"]
        if url not in pages:
            pages[url] = _page_texts(cache, url)
        key = _ws(c["text"])[:60]
        text = next((t for t in pages[url] if len(key) >= 20 and key in _ws(t)), None)
        if not text:
            missing += 1
            continue
        new = ck.split_text(text)
        flat_pos = _ws(text).find(key)
        end_pos = flat_pos + len(_ws(c["text"]))
        pos = 0
        for n in new:
            ln = len(_ws(n)) + 1
            if pos < end_pos and pos + ln > flat_pos:
                new_selected.append({"url": url, "title": c["title"], "text": n})
            pos += ln
    seen, uniq = set(), []
    for n in new_selected:
        if (n["url"], n["text"]) not in seen:
            seen.add((n["url"], n["text"]))
            uniq.append(n)
    raw = "\n".join(f"Source: {n['url']}\nTitle: {n['title']}\nContent: {n['text']}\n" for n in uniq)
    built = rc.build_context(raw, _tiers(profile), {}, 49152, 4, "sim", "research_report", rc.RunTypes())
    after = parse_chunks(built["text"]) if built["built"] else []
    res.update({"old_chunks_not_found_in_pages": missing, "chunks_after": len(after),
                "abrupt_after": sum(ck.abrupt_end(c["text"]) for c in after), "lwn_after": _lwn(after),
                "stats": {k: built["stats"][k] for k in ("junk_flagged_primary", "weak_chunks", "chunks_hard_cut", "blocks_split")}})
    return res


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for r in (run(Path(p)) for p in sys.argv[1:]):
        print(json.dumps(r, ensure_ascii=False, default=str))
