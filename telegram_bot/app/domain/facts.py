"""MP-30: the fact sheets the core wrote to trace.json (`content.fact_sheets`), facts.json and the quality fields."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping


def collect_sheets(trace: Any) -> List[Dict[str, Any]]:
    """The sheets of the run: one for a research report, one per subtopic report of a detailed one ([] when the core wrote none)."""
    content = trace.get("content") if isinstance(trace, Mapping) else None
    sheets = content.get("fact_sheets") if isinstance(content, Mapping) else None
    return [s for s in sheets if isinstance(s, dict)] if isinstance(sheets, list) else []


def collect_distribution(trace: Any) -> List[Dict[str, Any]]:
    """Detailed report: what each subtopic report got from the one sheet (`content.fact_distribution`; no facts, counts only)."""
    content = trace.get("content") if isinstance(trace, Mapping) else None
    dist = content.get("fact_distribution") if isinstance(content, Mapping) else None
    return [d for d in dist if isinstance(d, dict)] if isinstance(dist, list) else []


def all_facts(sheets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [f for s in sheets for f in (s.get("facts") or []) if isinstance(f, dict)]


def summarize(sheets: List[Dict[str, Any]], enabled: bool) -> Dict[str, Any]:
    """Quality fields: facts_count, facts_dropped (summed by reason) and the `fact_sheet` block; `failed` counts sheets with no usable fact."""
    dropped: Dict[str, int] = {}
    for s in sheets:
        for k, v in (s.get("dropped") or {}).items():
            if isinstance(v, int):
                dropped[k] = dropped.get(k, 0) + v
    failed = [s for s in sheets if not s.get("facts")]
    return {
        "facts_count": len(all_facts(sheets)),
        "facts_dropped": dropped,
        "fact_sheet": {
            "enabled": enabled, "sheets": len(sheets), "failed": len(failed), "errors": [str(s.get("error"))[:120] for s in failed if s.get("error")],
            "seconds": round(sum(float(s.get("seconds") or 0) for s in sheets), 1),
            "raw_count": sum(int(s.get("raw_count") or 0) for s in sheets),
            "truncated": any(bool(s.get("truncated")) for s in sheets),
            "shown": [(s.get("fit") or {}).get("shown") for s in sheets], "quotes_in_prompt": [(s.get("fit") or {}).get("quotes") for s in sheets],
        },
    }


def facts_json(run_id: str, sheets: List[Dict[str, Any]], distribution: Any = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"run_id": run_id, "facts_count": len(all_facts(sheets)), "sheets": sheets}
    if distribution:
        out["distribution"] = distribution
    return out


def llm_seconds(trace: Any, kind: str) -> float:
    content = trace.get("content") if isinstance(trace, Mapping) else None
    calls = content.get("llm_calls") if isinstance(content, Mapping) else None
    return round(sum(float(c.get("duration_s") or 0) for c in calls if isinstance(c, Mapping) and c.get("kind") == kind), 1) if isinstance(calls, list) else 0.0
