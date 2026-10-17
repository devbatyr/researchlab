#!/usr/bin/env python3
"""MP-15 offline evaluation (no search API is called).

  labels   rules of the junk-chunk filter on the labelled chunks of evals/mp22_label_sheet.md (full chunk text is taken from the
           context of the run in outputs/): per rule how many of the 37 `мусор` are removed and how many of the 65 `по теме` are lost.
  scraper  the old bs text (clean_soup + get_text) against the new one (researchlab_scrape.soup_to_text) on the pages of the
           source_map of given runs, downloaded directly (at most 2 at a time, 30 s timeout): characters, share of service lines,
           headings.  Needs bs4 and gpt_researcher: run it in the core image (PYTHONPATH=/usr/src/app).

  scripts/mp15_eval.py labels
  docker run --rm -v $PWD:/w -e PYTHONPATH=/usr/src/app -w /w --entrypoint python <core image> scripts/mp15_eval.py scraper RUN_DIR...
"""

from __future__ import annotations

import collections
import concurrent.futures
import glob
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "core_ext"))
sys.path.insert(0, str(ROOT / "telegram_bot"))

SHEET = ROOT / "evals" / "mp22_label_sheet.md"
CACHE = Path("/tmp/mp15_html")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _norm(t: str) -> str:
    return " ".join(t.split())


def labelled_chunks() -> list[dict]:
    from app.domain.context_analysis import parse_chunks

    rows, contexts = [], {}
    for line in SHEET.read_text(encoding="utf-8").splitlines():
        if not re.match(r"\| \d+ \|", line):
            continue
        c = [x.strip() for x in line.strip().strip("|").split(" | ")]
        rows.append({"id": int(c[0]), "topic": c[1], "run": c[2], "url": c[4], "sim_topic": float(c[6]), "sim_subq": float(c[7]),
                     "snippet": c[8].replace("\\|", "|"), "label": c[9]})
    for r in rows:
        if r["run"] not in contexts:
            d = glob.glob(str(ROOT / "outputs" / "*" / f"*{r['run']}"))[0]
            ctx = json.load(open(d + "/trace.json"))["content"]["context"]
            contexts[r["run"]] = [ch for x in ctx for ch in parse_chunks(x)]
        snip = _norm(r["snippet"])[:50]
        r["chunk"] = next((ch for ch in contexts[r["run"]] if ch["url"] == r["url"] and snip in _norm(ch["title"] + " — " + ch["text"])[:200]), None)
        r["junk"] = r["label"].startswith("мусор")
    return rows


def eval_labels() -> None:
    from researchlab_context import junk_reason

    rows = labelled_chunks()
    missing = [r["id"] for r in rows if r["chunk"] is None]
    verdict = {r["id"]: junk_reason(r["chunk"]["title"], r["chunk"]["text"]) if r["chunk"] else None for r in rows}
    junk, good = [r for r in rows if r["junk"]], [r for r in rows if not r["junk"]]
    by_rule: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        if verdict[r["id"]]:
            by_rule[verdict[r["id"]]][0 if r["junk"] else 1] += 1
    print(f"chunks {len(rows)} (not matched to a context: {missing}); `мусор` {len(junk)}, `по теме` {len(good)}")
    print("| rule | `мусор` removed | `по теме` lost |\n|---|---|---|")
    for rule, (j, g) in sorted(by_rule.items(), key=lambda kv: -kv[1][0]):
        print(f"| {rule} | {j} | {g} |")
    removed = sum(1 for r in junk if verdict[r["id"]])
    lost = [r["id"] for r in good if verdict[r["id"]]]
    print(f"| **all rules** | **{removed} of {len(junk)}** | **{len(lost)} of {len(good)}** (ids {lost}) |")
    for th in (0.60, 0.65, 0.70, 0.72):
        rem = sum(1 for r in junk if verdict[r["id"]] or r["sim_subq"] < th)
        los = sum(1 for r in good if verdict[r["id"]] or r["sim_subq"] < th)
        print(f"rules OR max-subquery similarity < {th:.2f}: removed {rem} of {len(junk)}, lost {los} of {len(good)}")
    print("not removed:", [r["id"] for r in junk if not verdict[r["id"]]])


# ---- scraper ---------------------------------------------------------------------------------------------------------------


def service_share(text: str) -> tuple[int, float]:
    """(lines, share of service lines): not a heading, at most 3 words and under 30 characters (menu items, fragments, bare numbers)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return 0, 0.0
    service = sum(1 for ln in lines if not ln.startswith("#") and len(ln.split()) <= 3 and len(ln) < 30)
    return len(lines), service / len(lines)


def fetch(url: str) -> str | None:
    import requests

    CACHE.mkdir(exist_ok=True)
    f = CACHE / (hashlib.md5(url.encode()).hexdigest() + ".html")
    if f.exists():
        return f.read_text(encoding="utf-8", errors="replace") or None
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": UA})
        ok = r.status_code == 200 and "html" in r.headers.get("content-type", "")
        f.write_text(r.text if ok else "", encoding="utf-8")
        return r.text if ok else None
    except Exception:
        f.write_text("", encoding="utf-8")
        return None


def eval_scraper(run_dirs: list[str]) -> None:
    from bs4 import BeautifulSoup
    from gpt_researcher.scraper.utils import clean_soup, get_text_from_soup
    from researchlab_scrape import soup_to_text
    from app.domain.source_meta import host_matches, host_of
    from app.domain.profiles import load_deny_domains

    deny = load_deny_domains()
    urls: list[str] = []
    for d in run_dirs:
        sm = json.load(open(Path(d) / "trace.json"))["content"].get("source_map") or {}
        urls += [u for u in sm.values() if u not in urls and not u.lower().endswith(".pdf") and not any(host_matches(host_of(u), x) for x in deny)]
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        pages = dict(zip(urls, ex.map(fetch, urls)))
    print("| url | old chars | new chars | old lines | new lines | old service % | new service % | old # headings | new # headings |\n|---|---|---|---|---|---|---|---|---|")
    tot = collections.Counter()
    shown = None
    lost_pages = []
    for u, html in pages.items():
        if not html:
            continue
        old = get_text_from_soup(clean_soup(BeautifulSoup(html, "lxml")))
        new = soup_to_text(clean_soup(BeautifulSoup(html, "lxml")))
        lost_pages.append((u, old, new))
        (lo, so), (ln, sn) = service_share(old), service_share(new)
        ho, hn = 0, sum(1 for x in new.splitlines() if x.startswith("#"))
        print(f"| {u[:70]} | {len(old)} | {len(new)} | {lo} | {ln} | {so*100:.0f} | {sn*100:.0f} | {ho} | {hn} |")
        for k, v in (("pages", 1), ("old_chars", len(old)), ("new_chars", len(new)), ("old_lines", lo), ("new_lines", ln),
                     ("old_service", round(so * lo)), ("new_service", round(sn * ln)), ("new_headings", hn)):
            tot[k] += v
        if "doc.dpdk.org/api/rte__ring_8h" in u:
            shown = new
    n = tot["pages"]
    short = [(u, len(o), len(w)) for u, o, w in lost_pages if len(w) < 0.5 * len(o)]
    print(f"\npages where the new text is under half of the old one: {len(short)} of {n}")
    for u, o, w in sorted(short, key=lambda x: x[2] / max(x[1], 1)):
        print(f"  {o} -> {w}  {u}")
    print(f"\npages {n}: chars old {tot['old_chars']} new {tot['new_chars']}; lines old {tot['old_lines']} new {tot['new_lines']}; "
          f"service lines old {tot['old_service']} ({100*tot['old_service']/max(tot['old_lines'],1):.0f} %) new {tot['new_service']} "
          f"({100*tot['new_service']/max(tot['new_lines'],1):.0f} %); headings in new text {tot['new_headings']}; failed downloads {len(pages) - n}")
    if shown:
        heads = [x for x in shown.splitlines() if x.startswith("#")][:12]
        print("doxygen page doc.dpdk.org/api/rte__ring_8h.html, first headings of the new text:", heads)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "labels":
        eval_labels()
    elif len(sys.argv) >= 3 and sys.argv[1] == "scraper":
        eval_scraper(sys.argv[2:])
    else:
        sys.exit(__doc__)
