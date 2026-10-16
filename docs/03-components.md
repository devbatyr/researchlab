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

Если якорь в апстриме не найден, сборка падает. Повторный запуск ничего не меняет (маркер `# researchlab-patch:<id>`).

| # | Файл ядра | Что меняет |
|---|---|---|
| 1 | `backend/server/server_utils.py` | Имя файла ≤160 байт UTF-8 — кириллица не ломает ext4 |
| 2, 2b | `llm_provider/generic/base.py` | `num_ctx` для Ollama из `OLLAMA_NUM_CTX` (32768); `think` из `OLLAMA_THINK` (`false`) в каждый вызов `get_chat_response` (`ainvoke` и `astream`); Ollama определяется по `isinstance(self.llm, ChatOllama)`; при пустом `content` — один повтор с `think=False`, в `llm_calls` отдельной записью с `retry_reason="empty_content"` (с ядра 0.3.8; до того ветка не срабатывала) |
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

### Модели Ollama

| Роль | Модель | Где используется |
|---|---|---|
| FAST | `qwen3.5:9b` | Суммаризация, вспомогательные шаги |
| SMART | `gemma4:12b` (`OLLAMA_THINK=false`) | Написание отчёта и разделов — самый долгий этап |
| STRATEGIC | `gemma4:12b` (`OLLAMA_THINK=false`) | Планирование подзапросов |
| EMBEDDING | `nomic-embed-text` | Сжатие контекста, RAG по `my-docs` |
