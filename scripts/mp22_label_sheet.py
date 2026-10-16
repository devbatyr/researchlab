#!/usr/bin/env python3
"""Label sheet for MP-22 (wave 2, PW-0.5): ~100 chunks of the wave 2 base contexts with nomic-embed-text similarities.

For every chunk of the given runs: cosine similarity of the chunk (title + text, as the core embeds it, no query/document
prefixes) with the topic and the maximum over the subqueries of its run. Chunks are taken equally per topic, spread evenly
over the whole range of the topic similarity (not only the top), at most 3 per URL. Output: a markdown sheet with an empty
column for the reviewer's label (по теме / мусор). Embeddings: Ollama /api/embed (OLLAMA_BASE_URL, default 192.168.1.20:11434).

  scripts/mp22_label_sheet.py RUN_DIR... --per-topic 17 --out evals/mp22_label_sheet.md
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import context_metrics as cm  # noqa: E402

MODEL = "nomic-embed-text"
EMBED_CHARS = 2000
SHOW_CHARS = 400


def embed(texts: list[str], base: str) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), 16):
        req = urllib.request.Request(f"{base}/api/embed", json.dumps({"model": MODEL, "input": texts[i:i + 16]}).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            out.extend(json.load(r)["embeddings"])
    return out


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def collect(run_dirs: list[Path]) -> list[dict[str, Any]]:
    rows = []
    for d in run_dirs:
        run = cm.analyze_run(d)
        meta, content = cm._load(d)
        raw = content.get("context") or []
        contexts = [raw] if isinstance(raw, str) else raw
        label = cm.topic_label(meta)
        subq = cm.subqueries_of(d)
        for ci, text in enumerate(contexts):
            parsed = cm.parse_chunks(text)
            for pc, mc in zip(parsed, run["contexts"][ci]["chunk_list"]):
                rows.append({"topic": label, "topic_text": meta.get("topic"), "run_id": meta["run_id"], "context": ci,
                             "n": mc["n"], "url": pc["url"], "tier": mc["tier"], "type": mc["type"], "title": pc["title"],
                             "text": pc["text"], "subqueries": subq})
    return rows


def select(rows: list[dict[str, Any]], per_topic: int) -> list[dict[str, Any]]:
    chosen = []
    for topic in sorted({r["topic"] for r in rows}):
        seen, per_url, pool = set(), {}, []
        for r in sorted((x for x in rows if x["topic"] == topic), key=lambda x: -x["sim_topic"]):
            key = " ".join(r["text"].lower().split())
            if key in seen or per_url.get(r["url"], 0) >= 3:
                continue
            seen.add(key)
            per_url[r["url"]] = per_url.get(r["url"], 0) + 1
            pool.append(r)
        k = min(per_topic, len(pool))
        idx = sorted({round(i * (len(pool) - 1) / (k - 1)) for i in range(k)}) if k > 1 else [0]
        chosen.extend(pool[i] for i in idx)
    return chosen


def cell(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", text).strip()[:limit].replace("|", "\\|")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--per-topic", type=int, default=17)
    ap.add_argument("--out", default="evals/mp22_label_sheet.md")
    ap.add_argument("--ollama", default=os.environ.get("OLLAMA_BASE_URL", "http://192.168.1.20:11434"))
    args = ap.parse_args()
    rows = collect([Path(p) for p in args.runs])
    texts = [f'{r["title"]}\n{r["text"]}'[:EMBED_CHARS] for r in rows]
    topics = sorted({(r["topic"], r["topic_text"]) for r in rows})
    queries = sorted({q for r in rows for q in r["subqueries"]})
    vec = embed(texts, args.ollama)
    qvec = dict(zip([t for _, t in topics] + queries, embed([t for _, t in topics] + queries, args.ollama)))
    for r, v in zip(rows, vec):
        r["sim_topic"] = cosine(v, qvec[r["topic_text"]])
        r["sim_subq"] = max((cosine(v, qvec[q]) for q in r["subqueries"]), default=float("nan"))
    chosen = select(rows, args.per_topic)
    lines = ["# Лист разметки для MP-22", "",
             f"Чанки контекстов базы волны 2 ({len(chosen)} из {len(rows)}), по {args.per_topic} на тему, равномерно по сходству с темой "
             "(от самых близких до самых далёких), не более 3 на один URL. Сходство — косинус `nomic-embed-text` (Ollama `/api/embed`, "
             "без префиксов, как в ядре) чанка (Title + текст, до 2000 симв.) с темой и максимум по подзапросам прогона. "
             "Колонка «метка» пустая: `по теме` / `мусор`.", "", "## Темы и подзапросы", ""]
    for label, text in topics:
        lines.append(f"- **{label}** — {text}")
    for r in {(x["run_id"]): x for x in rows}.values():
        lines.append(f'  - `{r["run_id"]}` подзапросы: ' + "; ".join(r["subqueries"]))
    lines += ["", "## Чанки", "", "| id | тема | run_id | n | URL | ярус | sim темы | sim подзапроса (макс) | текст (первые ~400 симв.) | метка |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(chosen, 1):
        lines.append(f'| {i} | {r["topic"]} | {r["run_id"]} | {r["n"]} | {r["url"]} | {r["tier"]} | {r["sim_topic"]:.3f} | '
                     f'{r["sim_subq"]:.3f} | {cell(r["title"] + " — " + r["text"], SHOW_CHARS)} | |')
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    sims = sorted(r["sim_topic"] for r in chosen)
    print(f"{len(chosen)} chunks of {len(rows)}; sim_topic min {sims[0]:.3f} median {sims[len(sims)//2]:.3f} max {sims[-1]:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
