# План исправлений Research Lab

> Основа: `AUDIT_REPORT.md` (ревизия `ff3de81`). Идентификаторы находок (A1, D2, S3, P0-4 …) ссылаются на него.
> План разбит на 5 этапов, каждый этап = 1 PR. Этап не начинается, пока предыдущий не прошёл
> критерии приёмки.

## Допущения (вместо открытых вопросов аудита)

Если что-то не так — поправьте, это меняет только отмеченные пункты.

| Вопрос | Принятое решение | На что влияет |
|---|---|---|
| Где работает | k3s, одна нода `voyager`, Helm-релиз `researchlab`, StorageClass `local-path`; docker-compose — только для локальной разработки | Этап 3, 1.13 |
| Хранилище состояния | PostgreSQL в том же Helm-чарте (отдельный инстанс, не общий с `mindbase`) | Этап 3 |
| Кто пользуется ботом | Несколько доверенных пользователей из allowlist | Очередь (1.7), run store (этап 3) |
| PDF/DOCX | `.md` отправляется всегда, PDF/DOCX — по кнопке | 4.3 |
| Запросы, которые просят дизайн | Предупреждать и давать выбор, не блокировать | 4.6 |
| Architecture Agent | Пока вне репо; контракт handoff делаем (этап 5) | 5.4 |
| SearXNG | Удаляем все следы, ретривер — только Tavily | 1.12 |
| Detailed-режим ~2 ч | Неприемлемо; цель ≤ 45 мин | 5.5 |

---

## Этап 1 — P0: стабильность и корректность (PR 1)

Минимальные точечные правки в **существующих** файлах, без переноса кода. Цель — перестать врать
пользователю и падать.

### 1.1 Закрепить образ GPT-Researcher (P0-1)

- `Dockerfile`: `FROM gptresearcher/gpt-researcher@sha256:<digest>`; digest снять с текущего рабочего образа:
  `docker inspect --format '{{index .RepoDigests 0}}' gptresearcher/gpt-researcher:latest`.
- Закрепить версии `pip install` (`langchain-ollama==…`, `langchain-core==…`, `tavily-python==…`) по
  `pip freeze` из работающего контейнера.
- Helm `values.yaml`: `tag: latest` → явный тег, `pullPolicy: IfNotPresent`.

### 1.2 Патч-скрипт с жёстким отказом (P0-1)

`scripts/patch_server_utils.py`:
- Общая функция `apply(path, patch_id, old, new)`: маркер `# researchlab-patch:<id>` → уже применён;
  якорь не найден → `sys.exit(1)` с именем патча и файла.
- Все 8 патчей (14 замен) через неё; `print("Warning …")` удалить.
- Отсутствующий целевой файл — тоже фатальная ошибка.

**Проверка:** `docker compose build gpt-researcher` проходит; повторный запуск скрипта внутри
контейнера — no-op; порча одного якоря → сборка падает.

### 1.3 Исправить усечение промпта (D2, D3)

`patch_server_utils.py`, патч №7:
- Удалить `content = content[:100000]` после добавления директив.
- Добавить бюджет на **контекст** до `generate_prompt(...)`:
  `max_ctx_chars = OLLAMA_NUM_CTX * PROMPT_CONTEXT_SHARE * CHARS_PER_TOKEN` (env, дефолты 0.65 и 3.0).
- То же для intro/conclusion (вместо жёстких 80 000).
- Замерить реальное соотношение символов и токенов: прогнать 3 русских и 3 английских отчёта через
  токенайзер Ollama (`prompt_eval_count` в ответе `/api/generate`), выставить `CHARS_PER_TOKEN`.

**Проверка:** в логах Ollama `prompt_eval_count` < `num_ctx` на detailed-прогоне; в финальном промпте
(временный debug-лог) есть строка `CRITICAL ENGINEERING & REPORTING DIRECTIVES`.

### 1.4 Отчёт из файла, а не из стрима (D1, P0-3)

`telegram_bot/bot.py`:
- Удалить `collected_report` и обработку `msg_type == "report"`.
- После `organize_research_task` читать `organized_files["md"]` (через `asyncio.to_thread`).

### 1.5 Валидация результата (P0-4)

`bot.py`, функция `run_research_ws`:
- `type == "error"` → исключение `BackendError(output)`.
- Выход из цикла без сообщения `path` → `BackendDisconnected`.
- После чтения `.md`: длина < `MIN_REPORT_CHARS` (env, 500) → статус «❌ Модель вернула пустой/неполный
  отчёт», файлы не отправляются.
- Только при успехе — «✅ Исследование завершено».

**Проверка:** остановить Ollama посреди прогона → бот сообщает об ошибке, а не об успехе.

### 1.6 Экранирование и лимиты сообщений (P0-5, 2.2)

`bot.py`:
- `from html import escape`; экранировать `query`, `filename`, `profile['short_desc']`, `str(e)`, строку
  статуса из логов GPTR — везде, где `parse_mode="HTML"`.
- Хелпер `clip(text, n)`; статус обрезать до 3500, текст ошибки до 500.
- Превью: убрать `parse_mode="Markdown"` (временно — plain text, нормальная конвертация на этапе 4).
- Пользователю показывать тип ошибки и короткое сообщение; traceback — только в лог.

**Проверка:** тема `std::vector<int> & a<b` проходит весь цикл.

### 1.7 Тайм-ауты и очередь (A1, A2, P0-6, P0-7)

`bot.py`:
- Цикл `async for` → `while True: await asyncio.wait_for(ws.recv(), RUN_IDLE_TIMEOUT_S)` (дефолт 1800).
- Весь прогон в `asyncio.timeout(RUN_TOTAL_TIMEOUT_S)` (дефолт 14400).
- `ConnectionClosed` → `BackendDisconnected` с кодом и причиной.
- Глобальный `RUN_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_RUNS)` (дефолт 1); пока прогон ждёт
  семафор — статус «⏳ В очереди, перед вами N».
- Обработка 429: ловить `TelegramRetryAfter`, ждать `retry_after`, интервал редактирования 4 с.
- Редактировать статус, только если текст изменился.

### 1.8 Organizer без гонок (D4, D5)

`telegram_bot/organizer.py`:
- Удалить шаг 2 (скан по mtime).
- Сигнатура `organize_research_task(query, file_paths, outputs_dir, run_id)`; каталог
  `YYYY-MM-DD/HH-MM_<topic>_<run_id[:6]>`.
- `shutil.move` не перезаписывает: при существующем файле — ошибка в лог.
- Вызов через `asyncio.to_thread`.
- Разовая уборка: перенести осиротевший `outputs/task_1791301185_…json` вручную.

### 1.9 Авторизация (S1, S2)

`bot.py`:
- Пустой allowlist = закрыто для всех; в ответ — ID пользователя для настройки; в лог — предупреждение
  при старте.
- Outer middleware `AuthMiddleware` на `dp.message` и `dp.callback_query`; убрать разрозненные
  `if not is_authorized` из хендлеров.

### 1.10 Загрузка документов (S3)

`bot.py`, `handle_document`:
- `filename = os.path.basename(doc.file_name or …)`, затем санитайзер (`[^\w.\- ]` → `_`).
- Белый список расширений `.pdf .md .txt .docx .csv`; лимит `doc.file_size ≤ 20 MB`.
- Существующее имя → суффикс `_1`, `_2`.

### 1.11 Отмена прогона (A3)

- Проверить на закреплённом образе: продолжает ли GPTR работу после закрытия сокета (смотреть нагрузку Ollama
  через `ollama ps` после `/cancel`).
- Если продолжает — зафиксировать в README как известное ограничение; полноценное решение — на этапе 5 (5.6).
- `cmd_cancel`: дождаться завершения задачи (`await asyncio.wait({task}, timeout=10)`) и отредактировать
  статус-сообщение на «🛑 Остановлено».

### 1.12 Окружение и инфраструктура (2.4)

- `telegram_bot/requirements.txt`: добавить `aiohttp`, убрать `aiofiles`, `python-dotenv`; оставить
  `pydantic-settings` (нужен на этапе 2). Убрать неиспользуемые импорты.
- `main()`: без токена → `sys.exit(1)` (fail-fast).
- `/status`: URL ядра из `GPTR_HTTP_URL` (env), модели из `FAST_LLM_MODEL`/`SMART_LLM_MODEL`/
  `OLLAMA_EMBEDDING_MODEL`, Tavily — без поискового запроса (проверка наличия ключа + кэш результата на 10 мин).
- `docker-compose.yml`: убрать `external: true` (compose создаёт сеть сам) либо создавать её в `start.sh`
  до `docker compose up`.
- `start.sh`, `test_stack.sh`: заменить `export $(grep … | xargs)` на `set -a; . ./.env; set +a`; удалить
  ветки SearXNG и fallback на голый docker.
- `.env.example`: удалить `SEARX_URL`, `SEARXNG_PORT`; добавить новые переменные этапа 1 с дефолтами.
- Удалить `scripts/organize_outputs.py` (дубль) — либо сделать его тонкой обёрткой над `organizer.py`.

### 1.13 Helm: то, что ломает работу в k3s

- **Стратегия деплоя бота `Recreate`.** Сейчас стратегия по умолчанию `RollingUpdate`: при каждом
  `helm upgrade` на короткое время живут два пода с long-polling → `TelegramConflictError`, а у старого пода
  обрывается активный прогон без уведомления.
- **Стратегия `Recreate` для gpt-researcher** — при одном GPU и hostPath два пода одновременно не нужны.
- `GPTR_HTTP_URL` в env бота строится из `researchlab.fullname`, как уже сделано для `GPTR_WS_URL`
  (сейчас `/status` работает только потому, что имя релиза совпало с захардкоженным).
- Новые переменные этапа 1 (`RUN_IDLE_TIMEOUT_S`, `RUN_TOTAL_TIMEOUT_S`, `MAX_CONCURRENT_RUNS`,
  `MIN_REPORT_CHARS`, `PROMPT_CONTEXT_SHARE`, `CHARS_PER_TOKEN`) → `values.yaml` → ConfigMap.
- Бот: `terminationGracePeriodSeconds: 30`; на SIGTERM — остановить polling, отредактировать статусы
  активных прогонов («⚠️ Бот перезапускается, прогон прерван»).
- `helm lint` и `helm template | kubectl apply --dry-run=server -f -` — в чек-лист PR.

### Приёмка этапа 1

- [ ] Сборка обоих образов проходит; порча якоря патча валит сборку.
- [ ] Ручные сценарии: обычный прогон; тема со спецсимволами; `/cancel` во время сбора; остановка
      Ollama во время синтеза; два пользователя одновременно; загрузка `../../x.md`; чужой пользователь.
- [ ] Ни в одном сценарии нет ложного «✅».
- [ ] `helm upgrade` во время простоя: в логах бота нет `TelegramConflictError`.
- [ ] README обновлён (новые env, известные ограничения).

---

## Этап 2 — P2-основа: настройки и модули (PR 2)

Перенос в новую структуру **без изменения поведения**. Иначе UI этапа 3 придётся писать дважды.

### 2.1 Структура

```
telegram_bot/
├── app/
│   ├── __main__.py
│   ├── config.py
│   ├── domain/{models.py, profiles.py, language.py}
│   ├── services/{gptr_client.py, progress.py, runner.py, artifacts.py, delivery.py, quality.py, health.py, store.py}
│   └── bot/{middlewares/auth.py, callbacks.py, keyboards.py, texts.py, progress_view.py, handlers/*.py}
├── tests/
└── pyproject.toml   # ruff, mypy, pytest
```

Dockerfile бота: `COPY app ./app`, `CMD ["python", "-m", "app"]`.

### 2.2 Шаги

1. `config.py` — `Settings(BaseSettings)` со всеми переменными из этапа 1 (схема — аудит, п. 6.2) плюс
   `database_url: PostgresDsn` (используется с этапа 3). Один экземпляр создаётся в `__main__` и
   передаётся через `dp["settings"]` / конструкторы. Ни одного `os.getenv` вне `config.py`.
2. `domain/models.py` — `ResearchRequest`, `RunRecord`, `RunStatus`, `Stage(IntEnum)`, `ProgressSnapshot`,
   `RunResult` (dataclass, frozen).
3. `domain/language.py` — единственный `detect_language`.
4. `services/gptr_client.py` — WS-протокол, тайм-ауты, типизированные исключения (из этапа 1). Без импортов aiogram.
5. `services/artifacts.py` — бывший `organizer.py`.
6. `services/runner.py` — семафор, очередь, реестр активных прогонов, отмена; на вход `ResearchRequest` +
   `on_progress`, на выход `RunResult`. Без импортов aiogram.
7. `services/health.py` — проверки из `/status`.
8. `bot/handlers/*` — разнести текущие хендлеры по файлам, логику — в сервисы.
9. `DEFAULT_RESEARCH_PROFILE` начинает реально читаться из настроек.
10. `scripts/cli_research.py` переписать на `runner` — запуск прогона из терминала с выводом прогресса.

### 2.3 Инструменты и тесты

- `ruff` + `mypy --strict` для `app/domain` и `app/services`.
- `tests/test_config.py` — парсинг allowlist, дефолты, ошибка без токена.
- `tests/test_artifacts.py` — раскладка, отсутствие коллизий, отказ при перезаписи (tmp_path).
- `tests/test_gptr_client.py` — локальный фейковый WS-сервер: успех, `error`, обрыв без `path`, idle-тайм-аут.
- Makefile/скрипт: `make lint test`.

### Приёмка этапа 2

- [ ] Поведение бота идентично этапу 1 (повторить ручные сценарии).
- [ ] `services/` и `domain/` не импортируют aiogram.
- [ ] `make lint test` зелёный.

---

## Этап 3 — PostgreSQL в Helm и хранилище прогонов (PR 3, часть P1)

### 3.0 Почему так

- Кластер однонодовый, операторов (CloudNativePG, Zalando) нет — ставить оператор ради одной базы на две
  таблицы избыточно. Делаем как у `mindbase`: **простой StatefulSet в нашем чарте**, но с паролем в Secret
  (у `mindbase` пароль `postgres` открытым текстом в env — не повторяем).
- Отдельный инстанс, а не база в `postgres` из `mindbase`: релизы не связаны, `helm uninstall` одного не
  ломает другой. Цена — ~100–250 MiB RAM.
- Bitnami-сабчарт не берём: с 2025 года образы Bitnami перенесены в `bitnamilegacy`/платный каталог.
- Опция внешней базы (`postgres.enabled: false` + `postgres.external.url`) — на случай, если позже
  захотите общий инстанс.

### 3.1 Helm: новые шаблоны

`helm/researchlab/templates/`:

| Файл | Содержание |
|---|---|
| `postgres-secret.yaml` | `POSTGRES_PASSWORD` + готовый `DATABASE_URL`. Пароль генерируется `randAlphaNum 32` **один раз**: через `lookup` берётся существующий Secret, чтобы `helm upgrade` не менял пароль. Аннотация `helm.sh/resource-policy: keep` |
| `postgres-statefulset.yaml` | 1 реплика, `postgres:16-alpine` (или зеркало в `localhost:5000`, как у `mindbase` — через values), `PGDATA=/var/lib/postgresql/data/pgdata`, `volumeClaimTemplates` на `local-path` 5Gi, readiness/liveness `pg_isready`, `securityContext.fsGroup: 999`, ресурсы 100m/256Mi → 1/512Mi |
| `postgres-service.yaml` | Headless + ClusterIP `{{fullname}}-postgres:5432`, наружу не публикуется |
| `postgres-backup-cronjob.yaml` | Ежедневно 04:00: `pg_dump -Fc` в hostPath `outputs/backups/` (тот же каталог, что уже на ноде), хранить 7 последних; `backup.enabled` в values |

Изменения в существующих:
- `deployment-telegram-bot.yaml`:
  - `DATABASE_URL` из Secret (`secretKeyRef`);
  - `initContainer` `wait-for-postgres` (`pg_isready` в цикле);
  - `initContainer` `migrate` — тот же образ бота, `alembic upgrade head`.
- `values.yaml`:

```yaml
postgres:
  enabled: true
  image:
    repository: postgres        # или localhost:5000/library/postgres
    tag: "16-alpine"
  database: researchlab
  user: researchlab
  storage:
    size: 5Gi
    storageClassName: local-path
  resources:
    requests: { cpu: 100m, memory: 256Mi }
    limits:   { cpu: "1",  memory: 512Mi }
  backup:
    enabled: true
    schedule: "0 4 * * *"
    keep: 7
  external:
    url: ""                     # используется, если enabled: false
```

- `_helpers.tpl`: `researchlab.databaseSecretName` (внутренний или внешний).
- `docker-compose.yml`: сервис `postgres:16-alpine` с томом — для локальной разработки и тестов, чтобы
  окружения не расходились.

**Проверка:** `helm upgrade researchlab ./helm/researchlab -n researchlab` → `postgres-0` Ready, бот
стартует после миграций; повторный `helm upgrade` не меняет пароль; `kubectl -n researchlab exec
postgres-0 -- psql -U researchlab -c '\dt'` показывает таблицы.

### 3.2 Слой доступа к данным

- Зависимости: `sqlalchemy[asyncio]>=2`, `asyncpg`, `alembic`.
- SQLAlchemy 2.0 async (Core или лёгкий ORM) + Alembic: миграции версионируются в репо
  (`telegram_bot/migrations/`), применяются initContainer'ом — без ручных `psql`.
- `services/store.py` — репозиторий с методами (`get_prefs`, `save_prefs`, `create_run`, `update_run`,
  `list_runs`, `mark_interrupted`, `duration_median`); остальной код про SQL не знает.
- Пул: `pool_size=5`, `pool_pre_ping=True` (Postgres может перезапуститься отдельно от бота).

### 3.3 Схема

```sql
CREATE TABLE user_prefs (
  user_id      BIGINT PRIMARY KEY,
  profile      TEXT NOT NULL,
  tone         TEXT NOT NULL,
  report_type  TEXT NOT NULL,
  source       TEXT NOT NULL,
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE runs (
  run_id         TEXT PRIMARY KEY,               -- 8 символов base32, влезает в callback_data
  user_id        BIGINT NOT NULL,
  chat_id        BIGINT NOT NULL,
  status_msg_id  BIGINT,
  request        JSONB NOT NULL,                 -- ResearchRequest
  status         TEXT NOT NULL,                  -- draft|queued|running|ok|degraded|failed|cancelled|interrupted
  stage          SMALLINT,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at     TIMESTAMPTZ,
  finished_at    TIMESTAMPTZ,
  sources        JSONB,                          -- URL из added_source_url
  report_chars   INTEGER,
  artifacts      JSONB,                          -- {md, pdf, docx, json, facts}
  quality        JSONB,                          -- результат quality.check
  error          TEXT
);
CREATE INDEX runs_user_created ON runs (user_id, created_at DESC);
CREATE INDEX runs_status ON runs (status) WHERE status IN ('queued', 'running');
```

### 3.4 Использование

- Настройки пользователя переживают рестарт (замена `user_configs`).
- Состояние конфигуратора — черновик в `runs` (`status=draft`); FSM `MemoryStorage` больше не нужен
  (черновики старше суток удаляет тот же бэкап-CronJob или задача при старте).
- **Очередь** из 1.7 опирается на `runs`: позиция = число `queued` раньше текущего. После рестарта
  очередь видна, а не теряется.
- При старте и на SIGTERM: `running`/`queued` → `interrupted`, пользователю — «⚠️ Бот перезапускался,
  прогон прерван. [🔁 Повторить]».
- Медианы длительности по `report_type` (`percentile_cont(0.5)`) — для оценки времени в UI.
- `sources` и `quality` в JSONB — основа для `/history`, кнопки «Источники» и замеров этапа 5.5.
- Импорт истории: одноразовый скрипт `scripts/import_outputs.py` — проходит `outputs/YYYY-MM-DD/*/trace.json`
  и заполняет `runs` (status, длительность, источники, объём). Сразу даёт медианы и `/history` по 17 прошлым прогонам.

### 3.5 Тесты

- `tests/test_store.py` на реальном Postgres: `testcontainers[postgres]` локально или сервис из
  `docker-compose` (`DATABASE_URL` из env). SQLite для тестов не подменяем — JSONB и `percentile_cont` не совпадут.
- Проверки: `alembic upgrade head` с пустой базы и `downgrade -1`; CRUD; `mark_interrupted`; медианы.

### Приёмка этапа 3

- [ ] `helm upgrade` поднимает `postgres-0` и мигрирует схему; пароль стабилен между апгрейдами.
- [ ] `kubectl -n researchlab delete pod -l app.kubernetes.io/component=telegram-bot` во время прогона →
      после старта пользователь получает «прогон прерван» с кнопкой «Повторить».
- [ ] `kubectl -n researchlab delete pod postgres-0` → бот переживает (pre-ping), данные на месте.
- [ ] Бэкап-CronJob отработал вручную (`kubectl create job --from=cronjob/…`), дамп восстанавливается в
      чистую базу.

---

## Этап 4 — P1: новый Telegram UI (PR 4)

Макеты — аудит, разд. 3.

### 4.1 Конфигуратор

- `bot/callbacks.py`: `CfgCB(run_id, field, value)`, `RunCB(run_id, action)`; `run_id` короткий (8 символов base32),
  чтобы уложиться в 64 байта `callback_data`.
- Ряды radio-кнопок: профиль (2+3), тон (4), глубина (3) с оценкой времени из store, источник (2, с числом
  документов в `my-docs`).
- Нажатие меняет черновик в store и перерисовывает клавиатуру (`edit_reply_markup`), без смены текста.
- Тексты — в `bot/texts.py`; описание профилей берётся из `profiles.py` (убрать дубль из `cb_menu_profiles`).
- `/profile` → дефолты пользователя той же клавиатурой.

### 4.2 Live Status

- `services/progress.py`: `apply_event(snapshot, event) -> snapshot` — чистая функция, маппинг по ключам
  `content` из аудита (п. 6.3).
- **Сначала** сверить форму `metadata` у `subqueries`, `added_source_url`, `subtopics_generated` по
  `outputs/*/trace.json`; скопировать 3 trace (summary, detailed, пустой `19-27`) в `tests/fixtures/traces/`.
- `bot/progress_view.py`: snapshot → текст (чек-лист этапов, счётчики, раздел k/M, полоса, elapsed),
  троттлинг 4 с, фоновый тикер 30 с для таймера, предупреждение при idle > 50% лимита.
- Кнопка «🛑 Остановить» под статусом.
- `tests/test_progress.py`: прогон фикстур → ожидаемая последовательность этапов и счётчиков.

### 4.3 Доставка

`services/delivery.py`:
- `extract_summary(md)`: секция `Заключение|Выводы|Conclusion|Summary`, иначе первые абзацы после H1;
  ≤ `PREVIEW_MAX_CHARS`, обрезка по границе абзаца.
- `md_to_tg_html(md)`: выбрать библиотеку (кандидаты: `chatgpt-md-converter`, `telegramify-markdown`) —
  сравнить на 5 реальных отчётах из `outputs/`, выбрать ту, что без ошибок парсинга; таблицы → «📊 таблица в файле».
- `split_message(html, 4096)`: по абзацам, без разрыва тегов.
- Fallback: любая `TelegramBadRequest` → plain text.
- Отчёт ≤ лимита → целиком в чат; больше → выжимка. `.md` отправляется всегда.
- Итоговая карточка редактирует статус-сообщение: время, число источников, объём, бейдж качества.
- Кнопки: `📕 PDF`, `📝 DOCX`, `🛡 Повторить с Critical`, `🎯 Другой профиль`, `📂 Источники (N)`.
  Файлы и параметры берутся из `runs` по `run_id`.
- `tests/test_delivery.py`: выжимка и сплит на реальных отчётах; длина каждой части ≤ 4096; валидный HTML.

### 4.4 Проверка качества

`services/quality.py`:
- Пустота/короткий отчёт, число CJK-символов, доля кириллицы в заголовках для RU-запроса.
- Итог: `OK` / `DEGRADED` (с причинами) / `FAILED`.
- CJK: удалять иероглифы в `.md` перед отправкой? — **нет**, только сообщать (правка содержимого молча
  исказит текст); исправление — на уровне промптов (этап 5).

### 4.5 Новые команды

- `/history` — 10 последних прогонов, кнопки «Открыть» (повторная отправка карточки) и «Повторить».
- `/queue` — активный прогон и очередь.
- `bot.set_my_commands(...)` при старте.

### 4.6 Pre-flight «запрос просит дизайн»

- Эвристика без LLM: ключевые слова (`топологи`, `архитектур… систем`, `спроектируй`, `схему системы`,
  `слои`, `design`, `topology`, `C4`) → строка-предупреждение в конфигураторе и кнопка «✍️ Переформулировать».
- Если эвристика даёт ложные срабатывания на тестовой выборке тем из `outputs/` — ослабить список.

### Приёмка этапа 4

- [ ] Полный цикл summary и detailed на телефоне: конфиг → прогресс → карточка → кнопки.
- [ ] Отчёт 80k символов (`10-06/17-53`) доставляется без ошибок.
- [ ] «Повторить с Critical» работает после рестарта бота.
- [ ] Тесты progress/delivery/store зелёные.

---

## Этап 5 — Профили, язык, качество, производительность (PR 5)

### 5.1 Рефакторинг профилей (2-я часть P2-3)

- Профиль → `pydantic`-модель; данные — `profiles/*.yaml` (по файлу на профиль) + `common_rules.{ru,en}.md`.
- Разделить `UNIVERSAL_ENGINEERING_RULES_*`:
  - общие: язык, no false balance, absence of evidence (без примеров про сокеты), FFI-атрибуция (только где уместна), no fluff;
  - доменные: OS/runtime-декомпозиция и примеры Kafka/MQTT → только `systems`; RF/даташиты → `hardware` и т.д.
- Исправить противоречие RU п.1 / п.7 («архитектурным схемам» → «техническому анализу и метрикам»).
- «as of 2026» → `as of {current_date}`, подставляется при сборке профиля.
- Правило про язык: добавить явный запрет CJK-символов в обеих версиях.
- Тест: каждый профиль собирается на обоих языках, нет незаполненных плейсхолдеров.

### 5.2 Язык — единый источник

- В патчах №3 и №7 — только `headers["language"]`; удалить локальные проверки кириллицы (4 реализации → 1 в боте).
- Новый патч: передавать `language` в генерацию подтем (`generate_subtopics` / `construct_subtopics`) —
  заголовки разделов на языке запроса.
- **Проверка:** detailed-прогон на русском → все H2/H3 на русском.

### 5.3 Борьба с CJK

- Промпт (5.1) + повторный замер на 5 прогонах.
- Если утечки остаются: опция `num_predict`/`repeat_penalty` не поможет — пробовать смену `FAST_LLM`
  для написания разделов или постобработку с переписыванием проблемных абзацев fast-LLM (только при
  `quality=DEGRADED`, отдельный флаг).

### 5.4 Handoff-контракт для Architecture Agent

- После отчёта — отдельный проход fast-LLM со structured output (JSON schema Ollama `format`):
  `facts.json` — `[{component, metric, value, unit, conditions, source_url, evidence_type, confidence}]`,
  `gaps.json` — `[{component, missing_metric, note}]`.
- Сохранять рядом с отчётом, включить в `CATALOG.md`, кнопка «🧾 Факты (JSON)».
- Дополнительно — в Postgres: таблица `facts(run_id FK, component, metric, value, unit, conditions,
  source_url, evidence_type, confidence)`. Architecture Agent тогда запрашивает факты SQL-ом по компоненту
  из всех прошлых прогонов, а не парсит файлы.
- Валидация схемой (`pydantic`); при невалидном ответе — один ретрай, затем пропуск с пометкой.

### 5.5 Производительность detailed-режима (цель ≤ 45 мин)

Последовательно, замеряя время на одной и той же теме после каждого шага:
1. `MAX_SUBTOPICS` 5 → 3–4 для detailed.
2. Дедупликация подзапросов между подтемами: передавать уже собранный контекст/URL, не искать повторно
   (патч `DetailedReport`, если возможно без глубокой переделки; иначе — пропустить).
3. Черновики разделов — `FAST_LLM`, финальная сборка — `SMART_LLM`.
4. Проверить `num_ctx` и `num_predict` для deepseek-r1: reasoning-токены съедают время.

Замеры уже лежат в `runs` (длительность, объём, качество, `request` с моделями) — сравнение до/после
одним SQL-запросом; итоги кратко зафиксировать в `docs/benchmarks.md`.

### 5.6 Долгосрочно: уход от строковых патчей (P2-8)

Оценить отдельно, после этапа 5: свой `server.py` в образе с WS-эндпоинтом, который создаёт подкласс
`GPTResearcher` с профилем как явным параметром, плюс корректная отмена серверной задачи при закрытии
сокета. Решение — по результату оценки объёма; в этот план не входит.

### Приёмка этапа 5

- [ ] 5 прогонов (по одному на профиль): язык заголовков верный, CJK = 0 или помечено бейджем.
- [ ] Detailed ≤ 45 мин на эталонной теме.
- [ ] `facts.json` валиден для 5 из 5 прогонов.

---

## Сводка

| Этап | PR | Содержание | Оценка |
|---|---|---|---|
| 1 | P0 | Стабильность, корректность, безопасность, Helm-стратегии деплоя | 1.5 дня |
| 2 | Архитектура | Settings, модули, тесты | 1–1.5 дня |
| 3 | P1 | PostgreSQL в Helm (StatefulSet, Secret, бэкапы), Alembic, run store, импорт истории | 1–1.5 дня |
| 4 | P1 | Новый UI: конфиг, прогресс, доставка, качество | 2 дня |
| 5 | P2 | Профили, язык, handoff, скорость detailed | 2–3 дня |

Каждый PR: ветка `fix/stage-N-…`, ручные сценарии из приёмки, обновление README и `.env.example`.
