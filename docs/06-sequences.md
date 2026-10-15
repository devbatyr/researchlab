# 6. Схемы последовательности

## 6.1 Исследование: от темы до отчёта

```mermaid
sequenceDiagram
    autonumber
    actor U as Владелец
    participant TG as Telegram API
    participant B as telegram-bot
    participant DB as postgres
    participant R as ResearchRunner
    participant G as gpt-researcher
    participant T as Tavily и веб
    participant O as Ollama
    participant FS as outputs/

    U->>TG: текст темы
    TG->>B: Message (long polling)
    B->>B: AuthMiddleware: ID в белом списке
    B->>DB: get_user_prefs
    B->>TG: конфигуратор (профиль, режим, тон, источник)
    U->>TG: кнопки, затем «🚀 Начать»
    TG->>B: CallbackQuery start_research
    B->>R: try_reserve (до первого await)
    B->>TG: «🚀 Исследование запущено»
    B->>DB: create_run(status=running), save_user_prefs
    B->>R: run_task(req) в фоновой задаче
    R->>G: WebSocket: start {task, report_type, tone, headers=профиль}

    G->>O: роль + подзапросы (STRATEGIC)
    G-->>R: logs: starting_research, planning_research, subqueries
    loop каждый подзапрос
        G->>T: поиск Tavily, скачивание страниц
        G->>O: эмбеддинги, сжатие контекста
        G-->>R: logs: running_subquery_research, added_source_url ×N
    end
    opt detailed_report
        G->>O: подтемы (с запретом топологии, патч 8)
        loop каждая подтема
            G->>T: свой поиск
            G->>O: написание раздела (SMART, 5–20 мин)
        end
    end
    G->>O: написание отчёта (SMART) + директивы профиля (патч 7)
    G-->>R: logs: writing_report … report_written
    G->>FS: task_<ts>_<тема>.md / .json
    G-->>R: path {md, json}

    R-->>B: on_progress(snapshot) на каждое событие
    B->>TG: edit статуса (тикер раз в 30 с, сразу при смене этапа)
    B->>DB: update_run(stage, sources) при смене этапа

    R->>FS: перенос в YYYY-MM-DD/HH-MM_<тема>_<id>/, CATALOG.md
    R->>R: check_report_quality (≥ 500 символов), check_report_truncated
    R->>FS: trace.json → контекст писателя
    R->>R: verify_grounding → пометки и баннер, ensure_sources_section
    R->>FS: report.md с YAML-метаданными (models, grounding, quality)
    R-->>B: RunResult(completed или degraded при обрыве)
    B->>DB: update_run(completed, report_chars, artifacts (относительные), sources)
    B->>TG: «✅ Завершено», превью ≤ 3500 (без YAML), файл report.md
    TG->>U: отчёт
```

Типичная длительность: summary — 2,5–4 мин на `gemma4:12b`; detailed — около 2 ч на прежней модели (на `gemma4:12b`
не замерен), из них написание разделов — 5–20 мин на раздел.

## 6.2 Отмена `/cancel`

```mermaid
sequenceDiagram
    actor U as Владелец
    participant B as telegram-bot
    participant R as ResearchRunner
    participant G as gpt-researcher
    participant O as Ollama
    participant DB as postgres

    U->>B: /cancel
    B->>R: cancel(user_id)
    R->>R: task.cancel(), ждать до 10 с
    R--xG: WebSocket закрыт
    G->>G: finally: running_task.cancel()
    G--xO: HTTP-запрос прерван
    R-->>B: RunResult(cancelled)
    B->>DB: update_run(cancelled)
    B->>U: «🛑 Исследование остановлено»
```

## 6.3 Перезапуск пода бота (`helm upgrade`, сбой, перезагрузка ноды)

```mermaid
sequenceDiagram
    participant K as kubelet
    participant B1 as telegram-bot (старый под)
    participant R as ResearchRunner
    participant DB as postgres
    participant TG as Telegram API
    participant B2 as telegram-bot (новый под)

    K->>B1: SIGTERM (grace 30 с)
    B1->>R: shutdown(): is_shutting_down, cancel, ждать 5 с
    R-->>B1: RunResult(cancelled)
    B1->>DB: update_run(interrupted)
    B1->>TG: «⚠️ Бот перезапускается, прогон прерван»
    K->>B2: старт (Recreate: после остановки старого)
    B2->>DB: init wait-for-postgres, alembic upgrade head
    B2->>DB: mark_interrupted(): running/queued → interrupted
    B2->>TG: правка статусов прерванных прогонов
    B2->>TG: start polling
```

Если старый под убит без SIGTERM (OOM, сбой ноды), прерванный прогон подхватывается вторым путём —
`mark_interrupted` при старте нового пода.

## 6.4 Ошибки прогона

```mermaid
sequenceDiagram
    participant B as telegram-bot
    participant R as ResearchRunner
    participant C as GPTRClient
    participant G as gpt-researcher

    R->>C: run(payload)
    alt ядро прислало type=error
        G-->>C: {"type":"error"}
        C-->>R: BackendError
    else нет событий дольше 1800 с
        C-->>R: BackendStalled
    else сокет закрыт без path
        C-->>R: BackendDisconnected
    else прогон дольше 14400 с
        C-->>R: TimeoutError
    else файлы не удалось перенести
        R->>R: ArtifactError
    else отчёт пустой или короче 500 символов
        R->>R: QualityValidationError
    end
    R-->>B: RunResult(failed, error_type, error_message)
    B->>B: update_run(failed), статус «❌ Произошла ошибка (тип): текст»
```
