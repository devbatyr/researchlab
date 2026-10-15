import ast
import json
import os
import re
import sys
from urllib.parse import urlparse


SOURCES_HEADING_RE = re.compile(
    r"(?im)^(?:#{1,6}\s+|\*{2}\s*)(?:\d+[\.\)]\s*)?(?:Sources|References|Reference\s+List|Bibliography|Источники|Ссылки)"
    r"(?:\s+\(collected automatically\))?\s*:?\*{0,2}\s*$"
)
NOT_STATED_RE = re.compile(r"Not stated in the collected sources", re.I)
INLINE_MARK = "\u26a0\ufe0f[not found in sources]"
NEAR_WINDOW_MARGIN = 1024  # same margin as quality.prompt_truncation_risk in the bot


def classify_fact(fact: str) -> str:
    """Rough type of a validator-flagged token: hex / function / number_unit / identifier."""
    if re.fullmatch(r"0[xX][0-9A-Fa-f]+", fact):
        return "hex"
    if fact.endswith("()") or re.fullmatch(r"\w+\(.*\)", fact):
        return "function"
    if re.match(r"^[\d.,]+\s*\S*$", fact):
        return "number_unit"
    return "identifier"


def llm_call_stats(calls):
    """Per-kind counts and sums from content.llm_calls, plus calls within NEAR_WINDOW_MARGIN of num_ctx."""
    by_kind = {}
    near = []
    for c in calls or []:
        if not isinstance(c, dict):
            continue
        k = by_kind.setdefault(c.get("kind", "other"), {"n": 0, "eval_count": 0, "duration_s": 0.0, "max_prompt_tokens": 0})
        k["n"] += 1
        k["eval_count"] += c.get("eval_count") or 0
        k["duration_s"] = round(k["duration_s"] + (c.get("duration_s") or 0.0), 1)
        k["max_prompt_tokens"] = max(k["max_prompt_tokens"], c.get("prompt_eval_count") or 0)
        pe, ctx = c.get("prompt_eval_count"), c.get("num_ctx")
        if isinstance(pe, int) and isinstance(ctx, int) and pe >= ctx - NEAR_WINDOW_MARGIN:
            near.append({"kind": c.get("kind"), "prompt_eval_count": pe, "num_ctx": ctx})
    return by_kind, near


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
            m = re.search(r"queries:\s*(\[.*\])", str(txt), re.S)  # greedy: queries may contain "]" (BR[2:0])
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

    # --- baseline card additions (MP-03 step) ---
    fm = re.match(r"^---\n(.*?)\n---\n", report_text, flags=re.DOTALL)
    fm_text = fm.group(1) if fm else ""
    m_tr = re.search(r"^\s+truncated:\s*(true|false)", fm_text, re.M)
    m_mpt = re.search(r"^\s+max_prompt_tokens:\s*(\d+)", fm_text, re.M)
    calls = (trace.get("content", {}) or {}).get("llm_calls") or []
    by_kind, near_window = llm_call_stats(calls)
    ascii_subs = [q for q in subqueries if isinstance(q, str) and q.isascii()]
    inline_marks = body.count(INLINE_MARK)
    fact_types = {}
    for f in ungrounded_facts:
        t = classify_fact(f)
        fact_types[t] = fact_types.get(t, 0) + 1

    metrics = {
        "truncated": (m_tr.group(1) == "true") if m_tr else None,
        "sources_sections": len(SOURCES_HEADING_RE.findall(body)),
        "ascii_subquery_ratio": round(len(ascii_subs) / len(subqueries), 2) if subqueries else None,
        "subqueries": subqueries,
        "llm_calls_total": len(calls),
        "llm_calls_by_kind": by_kind,
        "eval_count_total": sum(v["eval_count"] for v in by_kind.values()),
        "max_prompt_tokens": max((v["max_prompt_tokens"] for v in by_kind.values()), default=None)
        if calls else (int(m_mpt.group(1)) if m_mpt else None),
        "near_window_calls": near_window,
        "not_stated_count": len(NOT_STATED_RE.findall(body)),
        "validator_inline_marks": inline_marks,
        "validator_facts_by_type": fact_types,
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

def metrics_table(run_dirs):
    """Markdown table: one row per run directory."""
    rows = ["| run | chars | truncated | sources sections | ASCII subqueries | duration s | max prompt tokens | "
            "LLM calls | Σ eval_count | Not stated | validator marks (by type) |", "|" + "---|" * 11]
    for d in run_dirs:
        m = extract_metrics(d)
        if not m:
            continue
        kinds = ", ".join(f"{k}×{v['n']}" for k, v in m["llm_calls_by_kind"].items()) or "-"
        types = ", ".join(f"{k} {v}" for k, v in m["validator_facts_by_type"].items()) or "0"
        rows.append(
            f"| {os.path.basename(d.rstrip('/')).rsplit('_', 1)[-1]} | {m['chars']} | {m['truncated']} | "
            f"{m['sources_sections']} | {m['ascii_subquery_ratio']} | {m['duration_s']} | {m['max_prompt_tokens']} | "
            f"{kinds} | {m['eval_count_total']} | {m['not_stated_count']} | {m['ungrounded_count']} ({types}) |"
        )
    return "\n".join(rows)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--table":
        print(metrics_table(sys.argv[2:]))
    elif len(sys.argv) > 1:
        path = sys.argv[1]
        m = extract_metrics(path)
        print(json.dumps(m, indent=2, ensure_ascii=False))
