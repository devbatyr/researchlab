# 3. Схема компонентов

## 3.1 Контейнер `telegram-bot` (`telegram_bot/app/`)

Правило слоёв: `bot/` знает про Telegram; `services/` и `domain/` — нет (aiogram не импортируют).

```mermaid
flowchart TB
    tg["Telegram Bot API"]
    gptr["gpt-researcher /ws"]
    pg[("postgres")]
    fs[("outputs/, my-docs/")]
    ollama["Ollama"]

    subgraph BOT["bot/ — слой Telegram"]
        main["__main__.py<br/>сборка Bot, Dispatcher,<br/>старт и остановка"]
        auth["middlewares/auth.py<br/>белый список ID"]
        hbase["handlers/base.py<br/>/start /help /profile /status /cancel"]
        hcfg["handlers/config.py<br/>кнопки профиля, режима,<br/>тона, источника"]
        hres["handlers/research.py<br/>тема → конфигуратор → прогон,<br/>статус, доставка"]
        hdoc["handlers/documents.py<br/>загрузка в my-docs"]
        view["progress_view.py · keyboards.py<br/>texts.py · states.py"]
    end

    subgraph SVC["services/ — логика без Telegram"]
        runner["runner.py<br/>ResearchRunner: семафор,<br/>отмена, жизненный цикл прогона"]
        client["gptr_client.py<br/>WebSocket, idle/total тайм-ауты"]
        progress["progress.py<br/>событие → ProgressSnapshot"]
        artifacts["artifacts.py<br/>раскладка файлов, CATALOG.md"]
        quality["quality.py<br/>длина отчёта, обрыв"]
        delivery["delivery.py<br/>escape, clip, превью"]
        store["store.py<br/>StoreService: SQLAlchemy async"]
        health["health.py<br/>проверки для /status"]
    end

    subgraph DOM["domain/ и config"]
        models["models.py<br/>ResearchRequest, RunResult,<br/>ProgressSnapshot, RunRecord"]
        profiles["profiles/<br/>5 YAML-профилей, тональная матрица, EN-правила"]
        lang["language.py<br/>REPORT_LANGUAGE=english"]
        grounding["grounding.py<br/>проверка фактов,<br/>раздел источников"]
        cfg["config.py<br/>Settings (pydantic-settings)"]
    end

    tg --> main --> auth --> hbase & hcfg & hres & hdoc
    hres --> runner --> client --> gptr
    runner --> progress & artifacts & quality
    runner --> profiles & lang & grounding
    hres --> delivery & view & store
    hcfg --> store
    hbase --> health --> ollama
    health --> gptr
    store --> pg
    artifacts --> fs
    hdoc --> fs
    main --> store
    SVC -.-> models
    BOT -.-> cfg
```

| Компонент | Ответственность | Примечание as-is |
|---|---|---|
| `handlers/research.py` | Приём темы, конфигуратор с рядами кнопок, эвристики (проектирование, multi-topic), `try_reserve`, фоновая задача, обновление статуса (троттлинг 30 с, сразу при смене этапа), запись в БД, доставка выжимки Telegram HTML и файла `.md` с кнопками действий | Отправляет Markdown (`report.md`), кнопки «🛡 Повторить с Critical», «🎯 Другой профиль», «📂 Источники» |
| `services/runner.py` | Семафор (1 прогон), очередь, отмена, добавление YAML-метаданных в заголовок отчёта, сбор `RunResult` | Единый `run_id` (base32) для БД и `outputs/` |
| `services/gptr_client.py` | Протокол WebSocket; `BackendError` / `BackendDisconnected` / `BackendStalled` | idle 1800 с, total 14400 с |
| `services/progress.py` | Чистая функция: этап только растёт; счётчики подзапросов, источников, разделов | Счётчики и время отображаются в чек-листе статуса |
| `services/delivery.py` | Экранирование HTML, клиппинг, выжимка (раздел «Заключение» или введение), конвертер Markdown → Telegram HTML, разбивка сообщений | Безопасный HTML без коллизий тегов |
| `services/artifacts.py` | `outputs/task_*.ext` → `outputs/YYYY-MM-DD/HH-MM_<тема>_<id>/report.ext`, пересборка `CATALOG.md` | `CATALOG.md` содержит только MD и JSON ссылки |
| `services/store.py` | Настройки пользователя, CRUD прогонов, `mark_interrupted`, медианы длительности для оценки времени | Централизованная нормализация artifacts к `outputs/` |
| `domain/grounding.py` | Проверка фактов: идентификаторы, hex, функции, числа с единицами из отчёта ищутся в контексте писателя (`trace.json` → `content.context`); непойманные помечаются `⚠️[not found in sources]` и баннером `Fact check`; один раздел источников (`ensure_sources_section`, авто-раздел `## Sources (collected automatically)`), счётчик CJK как метрика | Смысловые ошибки не ловит — только отсутствие значения в источниках |
| `services/quality.py` | `check_report_quality` (≥ 500 символов) и `check_report_truncated` (нет Conclusion/Summary или оборванная последняя строка) → `quality.truncated`, статус `degraded`, баннер `Warning: Report truncated` | |
| `domain/heuristics.py` | Эвристики выявления запросов на системное проектирование и нескольких исследований в одном запросе (P16) | Предупреждения с кнопкой «✍️ Переформулировать», не блокируют прогон |
| `domain/profiles/` | YAML-конфиги 5 профилей, тональная матрица (директивы поиска и отчёта), динамическая сборка инженерных правил (смягчение NO FALSE BALANCE для Objective, ZERO FLUFF для Explanatory, формулы LaTeX) | Загрузка YAML при старте / по требованию, fail-fast (RuntimeError при повреждении/отсутствии профилей) |
| `bot.py`, `organizer.py`, `profiles.py` в корне `telegram_bot/` | Обёртки для обратной совместимости | Приложение их не использует |

## 3.2 Контейнер `gpt-researcher` (апстрим + патчи)

```mermaid
flowchart TB
    ws["backend/server<br/>websocket_manager · server_utils"]
    agent["gpt_researcher/agent.py<br/>GPTResearcher"]
    conductor["skills/researcher.py<br/>ResearchConductor"]
    qp["actions/query_processing.py<br/>генерация подзапросов"]
    writer["skills/writer.py<br/>ReportGenerator"]
    rg["actions/report_generation.py<br/>промпт отчёта"]
    prompts["prompts.py<br/>шаблоны, в т.ч. подтемы"]
    llm["llm_provider/generic/base.py<br/>ChatOllama"]
    retr["retrievers/tavily"]
    scr["scraper bs"]
    mem["memory + context compression<br/>nomic-embed-text"]
    files["write_text_to_md<br/>(патч 9: только .md)"]

    ws -->|"headers → GPTResearcher"| agent --> conductor
    conductor --> qp --> llm
    conductor --> retr & scr & mem
    agent --> writer --> rg --> llm
    conductor -->|"detailed: подтемы"| prompts
    ws --> files
```

### Патчи (`scripts/patch_server_utils.py`, применяются при сборке образа)

Группы 1–28 все существуют (пропусков в нумерации нет). Если якорь в апстриме не найден, сборка падает. Повторный запуск ничего не меняет (маркер `# researchlab-patch:<id>`).

| # | Файл ядра | Что меняет |
|---|---|---|
| 1 | `backend/server/server_utils.py` | Имя файла ≤160 байт UTF-8 — кириллица не ломает ext4 |
| 2, 2b | `llm_provider/generic/base.py` | `num_ctx` для Ollama из `OLLAMA_NUM_CTX` (32768); `think` по виду вызова (`OLLAMA_THINK_CALLS`, по умолчанию `subqueries,subtopics`; писатель никогда) и `num_predict` вида в каждый вызов `get_chat_response` (`ainvoke` и `astream`); Ollama определяется по `isinstance(self.llm, ChatOllama)`; при пустом `content` — один повтор с `think=False`, в `llm_calls` отдельной записью с `retry_reason="empty_content"` (с ядра 0.3.8; до того ветка не срабатывала) |
| 3 | `agent.py` | Роль и имя агента из `headers`; язык из `headers.language` |
| 4, 4b–c | `skills/researcher.py` | `subquery_guidance` профиля добавляется к роли при планировании; `headers` передаются в планирование; исходная тема не добавляется в подзапросы, если в ней кириллица/CJK (D1) |
| 4d | `document/document.py` | `.md` в «Моих документах» читается `TextLoader` — заголовки и таблицы сохраняются (P32) |
| 4e, 4f | `skills/researcher.py` | Режим `local`: документ ≤ бюджета (`num_ctx × 0.5 × 3` символов) передаётся целиком в исходном порядке; больше бюджета — режется по Markdown-заголовкам с «крошками» раздела и отбирается по подзапросам (P32; большие PDF — план MP-60) |
| 5a–f | `actions/query_processing.py` | Роль профиля — system-сообщением в генерации подзапросов (включая повторы); C1: подзапросы с кириллицей/CJK отбрасываются (число — в `trace.json`); C6: `pinned_subqueries` из `headers` (Hardware — `reference manual`) первыми; меньше 3 — нейтральные запасные |
| 6 | `skills/writer.py` | `headers` и роль передаются в генерацию отчёта |
| 7a–c | `actions/report_generation.py` | Директивы профиля в конец промпта (не режутся); бюджет контекста `num_ctx × 0.5 × 3.0` символов; язык; целевая длина `total_words = clamp(символов контекста / 15, 700, 2500)` (12e, MP-32) |
| 8 | `prompts.py` | Запрет подтем про топологию и интеграцию в detailed-режиме |
| 12a–d | `prompts.py` | Промпты отчёта, подотчёта и плана: без APA, автора/даты и «own opinion» (Objective — только факты источников), «Target ≈ N words, never pad» вместо «at least N words», отчёт кончается `## Conclusion`, затем `## References` (с ядра 0.3.9) |
| 15a–j | `report_generation.py`, `server_utils.py`, `prompts.py` | Нумерованные источники: чанки контекста группируются по URL, номера `[1..n]` на весь прогон, заголовок `[n] Source: <url>`; карта в `trace.json` → `content.source_map`; контекст в `<sources>`, цитирование `[n]`, скелет и чек-лист в сообщении отчёта; список источников модель не пишет, `## References` строит бот (с ядра 0.3.13, бот 0.6.11) |
| 9 | `backend/server/server_utils.py` | Генерация только Markdown (`.md`): убраны `write_md_to_pdf` и `write_md_to_word`, возвращает `{"md": ...}` |
| 10 | `backend/server/server_utils.py` | `CustomLogsHandler` копит контекст, который получил писатель, в `trace.json` → `content.context` (для проверки фактов) |
| 11a–l | `llm_provider/generic/base.py`, `utils/llm.py`, `actions/query_processing.py`, `actions/report_generation.py`, `backend/server/server_utils.py` | MP-03: каждый LLM-вызов пишется в `trace.json` → `content.llm_calls[]` (вид вызова, модель, `prompt_chars`, токены, длительность, `think`, `retry_reason`); вид задают декораторы `llm_kind`; `construct_subtopics` трассируется отдельно (прямой вызов цепочки) |
| 13 | `llm_provider/generic/base.py` | R-1.1: детектор вырожденного цикла в выводе (чистая функция, зеркало в `scripts/replay_writer.py`); используется патчем 2b |
| 14a–e | `actions/report_generation.py`, `prompts.py` | Фаза 3 волны 1: директивы по типу отчёта (PU-3.2), введение и заключение — «grounding», ограничения и открытые вопросы вместо выводов и «next steps» (PU-3.1), план оканчивается `Conclusion`, промпт подзапросов — формат вместо «objective opinion» (PU-3.3) |
| 16a–b | `utils/llm.py`, `backend/report_type/detailed_report/detailed_report.py` | R-5.1: `construct_subtopics` — один повтор с `think=false` при пустом ответе; нет подтем — ошибка `no_subtopics` вместо пустого detailed-отчёта |
| 17a–h | `researchlab_source_meta.py`, `researchlab_context.py` (`core_ext`), `actions/report_generation.py`, `skills/writer.py`, `backend/server/server_utils.py` | MP-11 / MP-21: контекст писателя собирает `build_context`: метаданные `Tier / Type / Version` в заголовке чанка, только новейшая версия документа, фиксированный порядок, ≤ K чанков на источник (`MAX_CHUNKS_PER_SOURCE`), дедуп, фильтр мусора, бюджет целыми чанками; `content.context_stats` и `dropped_old_versions` в трейс |
| 18a–e | `researchlab_search.py` (`core_ext`), `actions/query_processing.py`, `skills/researcher.py`, `backend/server/server_utils.py` | MP-12 / MP-13: поиск в два прохода (primary-домены, затем открытый) для pinned- и аспектных подзапросов, deny-фильтр до скрапинга, `content.search_stats`, аспекты темы в подзапросах |
| 19a–f | `retrievers/tavily/tavily_search.py`, `backend/report_type/basic_report/basic_report.py`, `backend/report_type/detailed_report/detailed_report.py`, `backend/server/server_utils.py` | R-2.2: причина сбоя Tavily (432 / 429 / 401 / 5xx) в трейсе; `no_sources` вместо отчёта без источников; подтема без источников пропускается (`subtopics_skipped`) |
| 20a–c | `researchlab_scrape.py` (`core_ext`), `scraper/beautiful_soup/beautiful_soup.py`, `scraper/pymupdf/pymupdf.py` | MP-15: текст страницы с заголовками `#` и срезанной обвязкой; PDF-скрапер возвращает текст (раньше падал), лимиты страниц/символов/размера/времени (`PDF_*`) |
| 21a–h | `researchlab_cache.py` (`core_ext`), `retrievers/tavily/tavily_search.py`, `utils/llm.py`, `actions/query_processing.py`, `skills/researcher.py`, `scraper/scraper.py`, `backend/server/websocket_manager.py` | `SEARCH_CACHE=off\|record\|replay`: запись и воспроизведение подзапросов, ответов Tavily, подтем, скачанных страниц и списка URL каждого подзапроса в `outputs/search_cache/<run_id>/` |
| 22a–c | `researchlab_chunking.py` (`core_ext`), `context/compression.py` | 2.1-б: чанки страницы режутся по предложениям и блокам (мягкий потолок 1000 симв.), таблицы, списки и блоки кода не рвутся; считаются разрезы внутри предложения |
| 23a–d | `researchlab_raw.py` (`core_ext`), `retrievers/tavily/tavily_search.py`, `scraper/scraper.py` | 2.1-г: `raw_content` Tavily (`TAVILY_RAW_FALLBACK`) — запасной текст страницы, когда скрапер вернул пусто; запись в `context_stats.raw_fallback` |
| 24 | `utils/llm.py` (+ `researchlab_context.py`) | А1: потолок контекста вызова `construct_subtopics` (`SUBTOPICS_CONTEXT_CHARS`, 40000; 0 — без потолка), целые чанки, слабые типы последними |
| 25a–e | `actions/report_generation.py`, `researchlab_context.py` (`core_ext`), `skills/researcher.py`, `prompts.py` | MP-31: писатель получает аспекты темы (`headers.aspects`) и пишет таблицу `## Coverage` перед `## Conclusion`; правило покрытия — в промпте подотчётов и в заключении |
| 26a–e | `researchlab_facts.py` (`core_ext`), `actions/report_generation.py`, `backend/server/server_utils.py` | MP-30: лист фактов (вызов 1 — SMART, `temperature_for("facts")`, `num_predict` листа, JSON); факт остаётся, только если цитата — подстрока источника; блок листа ставится сразу после контекста, инструкции профиля — после него (`_base_len`); детальный отчёт — один лист на основной контекст (`run_main_fact_sheet`), подотчёты получают раздачу `distribute` |
| 27a–d | `researchlab_gaps.py` (`core_ext`), `researchlab_cache.py` (`core_ext`), `skills/researcher.py`, `actions/report_generation.py` | MP-14 / R-4.3: второй проход поиска по пробелам листа (`no_facts`, `one_fact`, `no_primary`; не больше `GAP_SEARCH_MAX_QUERIES`); primary → open; новые чанки в контекст, перестройка контекста и листа; статистика `gap_search` в трейсе; в replay незаписанный запрос — без сети, `skipped_replay` |
| 28a–d | `query_processing.py`, `utils/llm.py`, `actions/report_generation.py`, `llm_provider/generic/base.py` (`core_ext`) | MP-33: температуры по виду вызова (`TEMPERATURE_SUBQUERIES` 0,3, `_SUBTOPICS` 0,3, `_FACTS` 0,1, `_WRITER` 0,35); писатель без рассуждения; в трейсе `call_kind`, `think`, `temperature`, `num_predict`, `eval_count` |

### Модели Ollama

| Роль | Модель | Где используется |
|---|---|---|
| FAST | `qwen3.5:9b` | Суммаризация, вспомогательные шаги |
| SMART | `gemma4:12b` (писатель без рассуждения) | Написание отчёта и разделов — самый долгий этап |
| STRATEGIC | `gemma4:12b` (писатель без рассуждения) | Планирование подзапросов |
| EMBEDDING | `nomic-embed-text` | Сжатие контекста, RAG по `my-docs` |
