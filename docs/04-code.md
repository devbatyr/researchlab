# 4. Схема кода

Классы и сущности бота (`telegram_bot/app/`) и схема базы данных.

## 4.1 Классы

```mermaid
classDiagram
    direction LR

    class Settings {
        +telegram_bot_token: str
        +telegram_allowed_user_ids: Set~int~
        +gptr_ws_url: str
        +gptr_http_url: str
        +ollama_base_url: str
        +database_url: str
        +max_concurrent_runs: int = 1
        +run_idle_timeout_s: float = 1800
        +run_total_timeout_s: float = 14400
        +min_report_chars: int = 500
        +status_edit_min_interval_s: float = 30
        +preview_max_chars: int = 3500
    }

    class ResearchRequest {
        +user_id: int
        +chat_id: int
        +status_msg_id: int
        +query: str
        +profile_id: str
        +report_type: str
        +tone: str
        +report_source: str
        +run_id: str
        +to_gptr_payload(profile, language) dict
    }

    class ProgressSnapshot {
        <<frozen>>
        +stage: Stage
        +last_log: str
        +subqueries_total: int
        +subqueries_done: int
        +sources: tuple
        +subtopics_total: int
        +subtopics_done: int
    }

    class RunResult {
        <<frozen>>
        +success: bool
        +status: RunStatus
        +error_type: str
        +error_message: str
        +report_content: str
        +organized_files: dict
        +duration_s: float
        +report_chars: int
        +grounding: dict
        +quality: dict
    }

    class Stage {
        <<IntEnum>>
        IDLE QUEUED PLANNING COLLECTING
        SYNTHESIS COMPLETED FAILED CANCELLED
    }

    class RunStatus {
        <<Enum>>
        draft queued running completed ok
        degraded failed cancelled interrupted
    }

    class ResearchRunner {
        -semaphore: Semaphore
        -active_tasks: dict~int, Task~
        -waiting_queue: list
        +is_shutting_down: bool
        +try_reserve(user_id) bool
        +set_task(user_id, task)
        +remove_task(user_id)
        +cancel(user_id) bool
        +run_task(req, on_progress, on_queue_update) RunResult
        +shutdown()
    }

    class GPTRClient {
        +ws_url: str
        +idle_timeout_s: float
        +total_timeout_s: float
        +run(payload, on_event) dict
    }

    class StoreService {
        +get_user_prefs(user_id) UserPrefs
        +save_user_prefs(...) UserPrefs
        +create_run(RunRecord) RunRecord
        +update_run(run_id, **fields) RunRecord
        +get_run(run_id) RunRecord
        +list_runs(user_id, limit) list
        +mark_interrupted() list
        +get_duration_medians() dict
    }

    class RunRecord {
        +run_id: str
        +user_id: int
        +status: str
        +request: dict
        +sources: list
        +artifacts: dict
    }

    class UserPrefs {
        +user_id: int
        +profile: str
        +tone: str
        +report_type: str
        +source: str
    }

    class BackendError
    class BackendDisconnected
    class BackendStalled

    ResearchRunner --> GPTRClient : использует
    ResearchRunner --> Settings
    ResearchRunner ..> ResearchRequest : принимает
    ResearchRunner ..> RunResult : возвращает
    ResearchRunner ..> ProgressSnapshot : передаёт в on_progress
    ProgressSnapshot --> Stage
    RunResult --> RunStatus
    GPTRClient ..> BackendError : бросает
    GPTRClient ..> BackendDisconnected : бросает
    GPTRClient ..> BackendStalled : бросает
    StoreService ..> RunRecord
    StoreService ..> UserPrefs
```

### Функции без классов

| Модуль | Функция | Что делает |
|---|---|---|
| `services/progress.py` | `apply_event(snapshot, event) -> snapshot` | Чистое преобразование по ключу `content`; этап только растёт |
| `services/artifacts.py` | `organize_research_task(query, file_paths, outputs_dir, run_id)` | Переносит файлы ядра в каталог прогона, не перезаписывает существующие |
| `services/artifacts.py` | `update_catalog(outputs_dir)` | Пересобирает `outputs/CATALOG.md` |
| `services/quality.py` | `check_report_quality(text, min_chars)` | Пустой или короче 500 символов — ошибка |
| `services/quality.py` | `check_report_truncated(text)` | Нет раздела `Conclusion`/`Summary` или оборвана последняя строка до источников → `quality.truncated`, статус `degraded` |
| `services/runner.py` | `format_yaml_metadata(...)` | YAML-frontmatter отчёта: тема, профиль, тон, модели, источники, длительность, `grounding`, `quality` |
| `domain/grounding.py` | `verify_grounding(report, context_chunks)`, `annotate_report_with_grounding(...)`, `ensure_sources_section(report, sources)`, `count_cjk_fragments(text)` | Проверка фактов по контексту писателя из `trace.json`, пометки `⚠️[not found in sources]` и баннер, единственный раздел источников, счётчик CJK как метрика |
| `services/delivery.py` | `escape_html`, `clip`, `extract_summary`, `markdown_to_telegram_html`, `split_telegram_message` | Безопасный HTML для Telegram, извлечение заключения, конвертер Markdown, разбивка |
| `domain/heuristics.py` | `check_system_design`, `check_multi_topic` | Проверка запроса на синтез архитектуры и разбиение на несколько исследований (P16) |
| `domain/profiles/` | `get_profile(id, language, tone)`, `get_all_profiles()`, `build_universal_rules(language, tone)` | Загрузка YAML-профилей, объединение базовых директив с директивами выбранного тона, генерация английских инженерных правил (E2) |
| `domain/language.py` | `detect_language(text)` | Определение кириллицы в теме — только для предупреждения в конфигураторе; язык отчёта всегда `REPORT_LANGUAGE=english` |

## 4.2 База данных (миграция `0001_initial_schema`)

```mermaid
erDiagram
    user_prefs {
        BIGINT user_id PK
        TEXT profile
        TEXT tone
        TEXT report_type
        TEXT source
        TIMESTAMPTZ updated_at
    }
    runs {
        VARCHAR32 run_id PK
        BIGINT user_id
        BIGINT chat_id
        BIGINT status_msg_id
        JSONB request "query, profile_id, report_type, tone, report_source"
        VARCHAR32 status "running, completed, failed, cancelled, interrupted"
        SMALLINT stage
        TIMESTAMPTZ created_at
        TIMESTAMPTZ started_at
        TIMESTAMPTZ finished_at
        JSONB sources "список URL"
        INT report_chars
        JSONB artifacts "md/json → путь, относительно outputs/"
        JSONB quality "passed, truncated, grounding{rate, counts}"
        TEXT error
    }
    user_prefs ||--o{ runs : "user_id (логическая связь, без FK)"
```

Индексы: `runs_user_created (user_id, created_at DESC)`; частичный `runs_status (status) WHERE status IN ('queued','running')`.

## 4.3 Профиль и тональная матрица (структура данных)

Конфигурации профилей хранятся в `domain/profiles/*.yaml` (`systems.yaml`, `hardware.yaml`, `local_ai.yaml`, `due_diligence.yaml`, `general.yaml`).
Для обратной совместимости `RESEARCH_PROFILES` в `domain/profiles/__init__.py` предоставляет словарный интерфейс.

Каждый профиль содержит:
- `report_requirements_en`: специфичные требования профиля к отчёту строго на английском (ссылки на первичные источники, таблицы регистров/P99/уязвимостей, формулы LaTeX);
- `base_subquery_guidance`: базовые директивы планирования подзапросов (строго на английском, P20);
- `recommended_tone`: рекомендуемый тон (Systems → Analytical, Hardware → Objective, Local AI → Explanatory, Due Diligence → Critical, General → Analytical);
- `tones`: матрица 4 тонов (Objective, Critical, Explanatory, Analytical) с полями интерфейса `hint_ru/en`, `when_ru/en`, поисковой директивой `search_directive` (строго на английском, P20) и директивой отчёта `report_directive_en`.

| Поле в результате `get_profile` | Куда уходит |
|---|---|
| `title`, `name`, `short_desc`, `focus_areas`, `tone_info` | Только UI бота (кнопки, подсказки тона) |
| `agent_name`, `role_prompt` | `headers` → патч 3 → роль агента в ядре |
| `subquery_guidance` (`base_subquery_guidance` + директива тона `search_directive`, строго на английском) | `headers` → патчи 4, 5 → планирование подзапросов |
| `report_instructions` (требования профиля `report_requirements_en` + директива тона `report_directive_en` + универсальные правила `build_universal_rules("english")`) | `headers.report_instructions` → патч 7 → конец промпта отчёта |
| Динамические универсальные правила | «Без ложного баланса» выключено для Objective; «Без определений» смягчено для Explanatory; формулы LaTeX разрешены во всех отчётах |
