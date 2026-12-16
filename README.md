# Research Lab

A personal research service: send a technical topic to a Telegram bot, get back a fact-checked Markdown report written by local LLMs.

> **TL;DR**
> - **What it does:** a Telegram bot takes a topic (for example "Linux io_uring internals"), the research core searches the web with Tavily, and local Ollama models write a cited Markdown report. A rule-based checker then marks every number or identifier it cannot find in the cited source.
> - **Key idea:** a 12B local model on one GPU is not enough by itself. The work goes into what reaches the model (source tiers, version filtering, numbered sources, a fact sheet), and every change is measured on fixed test sets before it ships.
> - **Main result:** reworking the prompts and the citation format cut semantic errors from **9.1 to 4.1 per report** in a blind review of 23 reports. Off-topic sections went from 14 to 0, and invented authors and dates from 8 to 0.

## Why

I needed short, sourced fact sheets about isolated technical components (kernel subsystems, chips, databases, model runtimes). I wanted them without sending my topics to a cloud LLM and without paying per token. Small local models invent things easily, so the project is mostly about making their errors visible and measurable.

## Architecture

```mermaid
flowchart LR
    U["Owner in Telegram"] -->|"topic, profile, tone"| B["telegram-bot<br/>aiogram 3"]
    subgraph CORE["GPT-Researcher core + researchlab patches"]
        Q["Sub-queries"] --> S["Search and scrape"]
        S --> C["Context builder<br/>tiers, versions, dedup"]
        C --> F["Fact sheet<br/>quotes must match source"]
        F --> W["Report writer"]
    end
    B -->|"WebSocket"| Q
    S --> T["Tavily Search API"]
    Q --> O["Ollama on local GPU<br/>gemma4:12b, qwen3.5:9b"]
    F --> O
    W --> O
    W -->|"report.md + trace.json"| V["Fact check<br/>claims vs cited source"]
    V --> B
    B --> P[("PostgreSQL 16")]
    B -->|"report card + .md file"| U
```

- **telegram-bot** (Python 3.11, aiogram 3): run configurator (5 profiles × 4 tones), WebSocket client, run lifecycle and cancellation, report delivery. Layered: `bot/` (Telegram) → `services/` → `domain/` (no Telegram imports).
- **gpt-researcher core**: upstream GPT-Researcher (FastAPI), pinned by image digest and patched at build time.
- **Fact check** (`telegram_bot/app/domain/grounding.py`, runs in the bot after the core finishes): every identifier, hex value, function name and number with a unit in a cited sentence is looked up in the text of source `[n]`. Facts it cannot find get an inline marker and a banner.
- **PostgreSQL**: user settings and run history (SQLAlchemy async, Alembic migrations).
- **trace.json** next to each report: the writer's full context, every LLM call (tokens, duration, temperature) and search stats. This makes any run reproducible offline.

**Built on [GPT-Researcher](https://github.com/assafelovic/gpt-researcher).** I did not write the research core. `scripts/patch_server_utils.py` applies 29 groups of patches (127 anchored edits) to the upstream image, plus 10 extension modules in `scripts/core_ext/`. The patches add: Ollama context and reasoning control per call type, numbered sources with a bot-built reference list, a context builder (source tiers, newest document version only, whole chunks, budget), two-pass domain-tiered search, a gap search, a fact sheet before writing, per-call LLM tracing, a search record/replay cache, and Markdown-only output. The build fails if an upstream anchor moves. The full list is in [docs/03-components.md](docs/03-components.md) (Russian).

## Key design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Local models via Ollama (`gemma4:12b` writer, `qwen3.5:9b` helper) | No per-token cost, topics stay private. `gemma4:12b` made the fewest semantic errors in a comparison with `qwen3:14b` and `phi4:14b` on three topics (2–4 min per report) | A 12B model still misreads sources. Reports are drafts for a human to check |
| Patch upstream GPT-Researcher, no fork or rewrite | Reuse a working search → scrape → write pipeline. Patches are idempotent and fail the build loudly | Tied to one pinned upstream version. 127 text-anchored edits are costly to move to a new upstream release |
| English only for topics, prompts and reports | 12–14B models drift into CJK text and noise in Russian, translation distorts terms, and Cyrillic costs 2–3× more tokens | The user writes topics in English (the bot UI is Russian) |
| Rule-based fact check against the cited source, not an LLM | Cheap, deterministic and easy to explain. 0 false "fabricated" markers in 15 reports | Finds missing values, not wrong meaning (e.g. a bit attributed to the wrong register) |
| LLM judge built but switched off | On 39 labelled claims: precision 0.85, recall 0.52, too many false flags on one topic | The class of errors it was built for stays unflagged |
| Writer runs without "thinking" | A/B on replayed contexts: 3,282 vs 6,575 output tokens and 58 vs 113 s per call, with 52 vs 55 errors | Reasoning is kept only for sub-query and subtopic planning |

Rule for all changes: at least 2 runs per topic or a replay on fixed contexts. A change counts as an improvement only if no metric gets worse ([docs/DECISIONS.md](docs/DECISIONS.md)).

## Evaluation

Quality is measured on six fixed topics: DPDK rte_ring, io_uring (short and detailed), Raft, STM32 SPI and PostgreSQL WAL.

- **Golden sets** (`evals/golden/`): for each topic, `must_mention` terms, `must_not_claim` regexes (real errors found in past reviews) and off-topic markers. Scored automatically by `scripts/score_report.py`.
- **Saved contexts** (`evals/contexts/`, 12 runs): the exact writer input from baseline runs. `scripts/replay_writer.py` replays the writer with prompt or model variants (`evals/variants/`), with no search noise.
- **Blind comparison** (`evals/blind/`): baseline and new reports are mixed under random letters, with run IDs and banners removed. One reviewer agent per topic counts high-severity errors, golden coverage and citation support (x/5). The baseline is re-reviewed in every pass, because the same baseline scored 0.5 and 1.25 with different reviewers.
- **LLM-as-judge labels** (`evals/judge_labels.yaml`): 40 hand-labelled claims (supported / not supported / contradicted / outdated proposal); results are in `evals/judge_results/`.
- **Labelled chunks** (`evals/mp22_label_sheet.md`): 102 context chunks labelled on-topic or junk, used to calibrate the similarity threshold.

| Change | Result | Source |
|---|---|---|
| Prompt rework + numbered sources | Errors per report 9.1 → 4.1; off-topic sections 14 → 0; invented authors/dates 8 → 0; time 0.36–0.42× of baseline | `plans/02-wave-1-prompts.md` |
| Source and context work + fact check by cited source | Serious errors per report 1.25 → 1.18 (same-pass baseline); 0 false "fabricated" markers in 15 reports | `plans/03`, `plans/04`, `docs/DECISIONS.md` |
| Fact sheet before writing (replay, same contexts) | Serious errors per report 0.92 → 0.67 | `plans/05-wave-4-synthesis.md` |
| Full synthesis wave (fact sheet + gap search), live runs | Serious errors 1.25 → **1.45**, `must_mention` 9.5 → 8.2 per report: **worse**, open debt | `plans/05-wave-4-synthesis.md` |
| Similarity threshold 0.35 → 0.70 (rejected) | Primary sources in context: 30.9% → 0% (rte_ring), 35.7% → 0% (Raft) | `plans/03-wave-2-sources-context.md` |

Results from different review passes use different baselines. Compare numbers within a row, not across rows.

## Tech stack

Python 3.11 · aiogram 3 · WebSocket · FastAPI (GPT-Researcher) · Ollama (`gemma4:12b`, `qwen3.5:9b`, `nomic-embed-text`) · Tavily · PostgreSQL 16 · SQLAlchemy async + Alembic · Docker · k3s · Helm · pytest (~690 test functions) · ruff · mypy

## Quick start

You need an Ollama host with the three models pulled, a Tavily API key and a Telegram bot token.

```bash
# docker compose (single machine)
cp .env.example .env        # set TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USER_IDS, TAVILY_API_KEY, OLLAMA_BASE_URL
docker compose up -d --build   # the compose file pulls postgres from a local registry; change it to postgres:16-alpine if needed

# or k3s / Kubernetes with Helm
docker build -t <registry>/researchlab/gpt-researcher:<tag> .
docker build -t <registry>/researchlab/telegram-bot:<tag> --target prod telegram_bot
helm upgrade --install researchlab ./helm/researchlab -n researchlab --create-namespace \
  --set image.registry=<registry> --set gptResearcher.image.tag=<tag> --set telegramBot.image.tag=<tag> \
  --set config.ollamaBaseUrl=http://<ollama-host>:11434 --set config.telegramAllowedUserIds=<your-telegram-id> \
  --set secrets.telegramBotToken=<token> --set secrets.tavilyApiKey=<key>

# run a topic without Telegram (inside the bot pod)
scripts/run_in_bot_pod.sh "Linux io_uring SQPOLL internals" --profile systems --tone Analytical

# tests and lint (in the bot's test image)
make test && make lint
```

Reports land in `outputs/YYYY-MM-DD/HH-MM_<topic>_<run_id>/report.md` with `trace.json` next to them.

## How it was built

I built it with a spec-driven multi-agent AI workflow. An architect model wrote the master plan and the wave specs with acceptance criteria and metrics, executor models implemented one item at a time with tests, and a lead/reviewer model checked each diff, metrics and report review before I approved the deploy. The specs, review logs and backlog are in [plans/](plans/); these and all internal docs are in Russian.

## Status & what I'd do differently

- **Status:** a single-user tool running on a single-node k3s cluster. Waves 0–4 are closed, some with open issues. The wave 5 code (report card, short "deepen" follow-ups instead of a 2-hour detailed mode, a local library of primary sources) is done. Its live acceptance is waiting for reference manuals and Tavily credits.
- **Accuracy has plateaued.** After the prompt work, most remaining errors come from the sources (old versions, unmerged RFC patches) or from misreading them. Waves 2–4 did not cut serious errors further. The output is a draft that a human must check.
- **I would set up the blind-review protocol on day one.** Early passes were not comparable because reviewer strictness changed between them.
- **I would put primary sources first.** A small curated library of reference manuals, plus maybe a thin fork of the core, would have been better than tuning web search through 127 patches.

---

Russian original README: [docs/README.ru.md](docs/README.ru.md). Architecture docs (C4, Russian): [context](docs/01-context.md) · [containers](docs/02-containers.md) · [components](docs/03-components.md) · [code](docs/04-code.md) · [deployment](docs/05-deployment.md) · [sequences](docs/06-sequences.md) · [decisions](docs/DECISIONS.md) · [usage](docs/USAGE.md).
