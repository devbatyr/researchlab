import ast
import json
import os
import re
import sys
from urllib.parse import urlparse

def extract_metrics(run_dir: str):
    md_path = os.path.join(run_dir, "report.md")
    tr_path = os.path.join(run_dir, "trace.json")

    if not os.path.exists(md_path) or not os.path.exists(tr_path):
        print(f"Error: {run_dir} is missing report.md or trace.json")
        return None

    with open(md_path, "r", encoding="utf-8") as f:
        report_text = f.read()

    with open(tr_path, "r", encoding="utf-8") as f:
        trace = json.load(f)

    # duration and chars
    m_dur = re.search(r"duration_seconds:\s*(\d+)", report_text)
    dur = int(m_dur.group(1)) if m_dur else 0
    body = re.sub(r"^---\n.*?\n---\n", "", report_text, flags=re.DOTALL)
    chars = len(body.strip())

    # subqueries
    subqueries = []
    for ev in trace.get("events", []):
        txt = ev.get("data", {}).get("output", "")
        if "I will conduct my research based on the following queries:" in str(txt):
            m = re.search(r"queries:\s*(\[.*?\])", str(txt))
            if m:
                try:
                    subqueries = ast.literal_eval(m.group(1))
                except Exception:
                    pass
    c1_dropped = trace.get("content", {}).get("c1_dropped_subqueries", 0)
    has_ref = any("reference manual" in s.lower() for s in subqueries)

    # subqueries language
    sub_lang = "English" if all(bool(re.match(r"^[a-zA-Z0-9_\s\.,:\-\'\"/]+$", s)) for s in subqueries) else "Mixed/Other"

    # sources & domains
    sources = list(trace.get("content", {}).get("sources", []))
    ctx = trace.get("content", {}).get("context", [])
    ctx_str = "\n".join(ctx) if isinstance(ctx, list) else str(ctx)
    for u in re.findall(r"Source:\s*(https?://\S+)", ctx_str):
        if u not in sources:
            sources.append(u)
    for u in re.findall(r"\[.*?\]\((https?://\S+)\)", body):
        if u not in sources:
            sources.append(u)

    domains = set()
    for s in sources:
        u = urlparse(s)
        if u.netloc:
            domains.add(u.netloc.replace("www.", ""))

    # CJK & non-latin
    cjk_re = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uF900-\uFAFF]")
    cjk_count = len(cjk_re.findall(body))

    nocode = re.sub(r"```.*?```", "", body, flags=re.DOTALL)
    nocode = re.sub(r"`.*?`", "", nocode)
    nolinks = re.sub(r"https?://\S+", "", nocode)
    # Exclude standard emojis used in headings/admonitions: ⚠️
    non_latin = re.findall(r"[^\x00-\x7F\s⚠️]", nolinks)
    non_latin_count = len(non_latin)

    # thinking
    thinking = bool(re.search(r"<(?:think|thought)>|Okay, let me|Let me analyze", body, re.I))

    # validator facts
    m_banner = re.search(r"> ⚠️ \*\*Fact check:\*\* (\d+) values not found in the collected sources:(.*?)\(marked in text\)\.", body)
    ungrounded_facts = []
    if m_banner:
        ungrounded_facts = [x.strip().strip("`") for x in m_banner.group(2).split(",") if x.strip()]

    m_rate = re.search(r"rate:\s*([\d\.]+)", report_text)
    grounding_rate = float(m_rate.group(1)) if m_rate else 1.0

    # sources section & inline links
    has_sources_sec = bool(re.search(r"(?im)^(?:#{1,6}\s+|\*{2}\s*)(?:Sources|References|Bibliography|Источники|Ссылки)", body))
    has_inline_links = bool(re.search(r"\[.*?\]\(https?://.*?\)", body))

    metrics = {
        "report_path": md_path,
        "duration_s": dur,
        "duration_m": round(dur / 60, 1),
        "chars": chars,
        "subqueries_count": len(subqueries),
        "subqueries_lang": sub_lang,
        "c1_dropped": c1_dropped,
        "has_ref_manual": has_ref,
        "domains_count": len(domains),
        "domains": sorted(list(domains)),
        "cjk_count": cjk_count,
        "non_latin_count": non_latin_count,
        "has_thinking": thinking,
        "grounding_rate": grounding_rate,
        "ungrounded_count": len(ungrounded_facts),
        "ungrounded_facts": ungrounded_facts,
        "has_sources_sec": has_sources_sec,
        "has_inline_links": has_inline_links,
    }
    return metrics

if __name__ == "__main__":
    if len(sys.argv) > 1:
        path = sys.argv[1]
        m = extract_metrics(path)
        print(json.dumps(m, indent=2, ensure_ascii=False))
