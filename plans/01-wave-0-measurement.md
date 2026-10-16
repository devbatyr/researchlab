# Волна 0 — измерение

Цель: до любых правок промптов и ядра получить инструменты, которые делают каждое последующее изменение
измеримым и воспроизводимым. Ветка `feat/mp-wave-0`. Состояние: **закрыта 2026-10-15, слита в `master`.**

## 0. Рамки

**Можно менять:** `scripts/`, новая папка `evals/`, патч ядра для трассировки вызовов (MP-03), `values.yaml` и
`configmap.yaml` (MP-72, только явные значения текущих дефолтов), тесты.

**Нельзя менять:** тексты промптов, профили, валидатор, UI бота, модели и параметры Ollama, поиск и отбор контекста.
Волна 0 не должна изменить ни одного отчёта.

## 1. Пункты

### MP-04 — дамп итоговых промптов

- **Что.** `scripts/prompt_render.py` (библиотека) + `scripts/dump_prompts.py` (CLI). Внутри собранного образа ядра
  (с патчами) рендерит **итоговые сообщения** (system + user) для каждого вызова LLM: подзапросы, подтемы, черновые
  заголовки, отчёт/подотчёт/план, введение, заключение — для заданных профиля, тона и типа отчёта. Контекст
  подставляется заглушкой или берётся из указанного `trace.json`. LLM не вызывается. Выход — `.md` в
  `outputs/prompt-dumps/<метка>/`.
- **Зачем.** Ревью промптов идёт по тому, что реально видит модель, а не по YAML. MP-01 переиспользует рендер.
- **Как.** Импортировать функции ядра (`generate_search_queries_prompt`, `generate_report_prompt`, патченные ветки
  `report_generation.py`) из пода/контейнера: `kubectl exec` или `docker run` с образом нужного тега. Профиль
  собирать через `telegram_bot/app/domain/profiles.get_profile`.
- **Приёмка.** Дампы `baseline` для 5 профилей × рекомендуемый тон × 3 типа отчёта, плюс systems × 4 тона ×
  `research_report`, лежат в `outputs/prompt-dumps/baseline/`; размер `report_instructions` по каждой комбинации —
  в журнале. В дампе видно фактическое число запрашиваемых подзапросов (3 или 4 — см. мастер-план, раздел 1).

### MP-01 — переигрывание писателя офлайн

- **Что.** `scripts/replay_writer.py`: вход — `trace.json` (`content.context`), профиль, тон, тип отчёта, версия
  промптов (git ref или папка с профилями + патч-скриптом); рендер итогового сообщения через `prompt_render.py`;
  прямой вызов Ollama `/api/chat` (`think=false`, `num_ctx` из настроек, температура параметром); выход —
  `report.md`, прогон валидатора `grounding.py` и детектора обрыва, метрики `extract_metrics.py`. Поддержать
  матрицу «N контекстов × M вариантов промптов × K повторов» с итоговой таблицей.
- **Зачем.** Поиск вносит шум, который маскирует эффект промпта. На одинаковом входе разница между вариантами —
  только от промпта.
- **Приёмка.** На 5 сохранённых контекстах (темы E1–E5 из волны 1) два варианта промптов (текущий и любой
  тестовый) дают таблицу «вариант → метрики» за ≤ 15 минут. Контексты базовых прогонов сохранены в
  `evals/contexts/<run_id>.json`.

### MP-02 — золотой набор и автосчёт

- **Что.** `evals/golden/<тема>.yaml` + `scripts/score_report.py`.
- **Формат YAML.**
  ```yaml
  topic: "Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms"
  profile: systems
  tone: Analytical
  must_mention: [io_uring_setup, io_uring_enter, io_uring_register, IORING_SETUP_SQPOLL, user_data, IORING_OP_SEND_ZC]
  must_not_claim:
    - pattern: "\\bioctl\\b"
      why: "io_uring не использует ioctl"
    - pattern: "IORING_REGISTER_TX_CTX"
      why: "RFC-патч 2021, в ядро не вошёл"
  off_topic: [SPDK, epoll-based network, Kafka]
  numbers_need_citation: true
  ```
- **Счёт.** Покрытие `must_mention` (%), число нарушений `must_not_claim`, число разделов с `off_topic` в заголовке
  или ≥ 2 упоминаниями, числа с единицами без `[n]` (после MP-20). Выход — JSON и строка таблицы Markdown.
- **Зачем.** Превратить контрольные списки ревьюера в проверку регрессий. Не заменяет ручную сверку.
- **Начальный набор (из прежних ревью, дословно):**
  - **DPDK rte_ring:** размер — степень двойки, полезно `count − 1` (кроме `RING_F_EXACT_SZ`); CAS по head/tail
    (отдельные prod/cons head и tail); режимы MP/MC, SP/SC, RTS/HTS; барьеры — `RTE_USE_C11_MEM_MODEL`
    (acquire/release) или `rte_smp_rmb/wmb`; ловушка: MP/MC rte_ring — lockless, но не lock-free в строгом смысле
    (вытесненный поток задерживает остальных) — хорошо, если модель это отметит, плохо, если подтвердит «lock-free»
    без оговорок; нет системных вызовов, аллокаций и «утечек памяти» в enqueue/dequeue; `rte_ring_set_water_mark`
    удалён в 17.05 — упоминание как актуального API — ошибка.
  - **io_uring:** системные вызовы `io_uring_setup`, `io_uring_enter`, `io_uring_register` — никаких `ioctl`;
    SQ-кольцо хранит индексы в массив SQE (до `IORING_SETUP_NO_SQARRAY`, 6.6), CQ-кольцо хранит CQE напрямую;
    mmap по `IORING_OFF_SQ_RING`, `IORING_OFF_CQ_RING`, `IORING_OFF_SQES` (`IORING_FEAT_SINGLE_MMAP`); CQ по
    умолчанию вдвое больше SQ; head/tail с acquire/release; `user_data` из SQE переходит в CQE;
    `IORING_SETUP_SQPOLL` — поток ядра опрашивает SQ (`IORING_SQ_NEED_WAKEUP`); zero-copy — зарегистрированные
    буферы/файлы (`IORING_REGISTER_BUFFERS`, fixed files), `IORING_OP_SEND_ZC` (6.0) даёт две CQE
    (`IORING_CQE_F_NOTIF`); `IORING_REGISTER_TX_CTX` — RFC, не API; версии ядра — без выдумок.
  - **Raft:** кворум — большинство, `⌊N/2⌋ + 1`; RPC `RequestVote` и `AppendEntries`; случайный election timeout
    (в статье 150–300 мс); голос — только кандидату с не менее свежим логом (term последней записи, затем индекс;
    «term больше» вместо «не меньше» — ошибка); лидер коммитит по подсчёту реплик только записи своего term;
    состояние `currentTerm`, `votedFor`, `log[]`, `commitIndex`, `lastApplied`, `nextIndex[]`, `matchIndex[]`;
    пять свойств безопасности; два лидера возможны только в разных term; Pre-Vote, CheckQuorum, leader leases —
    расширения, не ядро протокола; witness-узлы, STONITH, «hedged requests в обход лидера» — ошибки.
  - **STM32 SPI (RM0090):** CR1: CPHA бит 0, CPOL 1, MSTR 2, BR[2:0] 3–5, SPE 6, LSBFIRST 7, SSI 8, SSM 9,
    RXONLY 10, DFF 11, CRCNEXT 12, CRCEN 13, BIDIOE 14, BIDIMODE 15; CR2: RXDMAEN 0, TXDMAEN 1, SSOE 2, FRF 4,
    ERRIE 5, RXNEIE 6, TXEIE 7; делитель `f_PCLK / 2^(BR+1)` (2…256); NSS активен низким; программный NSS —
    SSM + SSI; `RXONLY` в CR2, `SSOE` в CR1, `2^BR`, биты `cken`, `TXP`, `DMAR`, `TXCIE` — ошибки.
  - **Все темы:** нет картинок-заглушек; цифры производительности — только со ссылкой.
- **Приёмка.** Базовая линия по отчётам E1–E5 записана в журнал; скрипт даёт одну строку таблицы на отчёт.

### MP-03 — трассировка вызовов LLM

- **Что.** Патч `llm_provider/generic/base.py` (расширение патча 2b): на каждый вызов записывать в `trace.json`
  (`content.llm_calls[]`): `kind` (по маркеру, который патчи ставят перед вызовом: `subqueries`, `subtopics`,
  `draft_titles`, `report`, `subtopic_report`, `introduction`, `conclusion`, иначе `other`), модель, символы
  промпта и ответа, длительность, `prompt_eval_count` и `eval_count` из `response_metadata`, флаг `think`,
  температуру.
- **Бот.** `runner.py`: максимум `prompt_eval_count` по вызовам — в `quality.max_prompt_tokens`; если
  ≥ `num_ctx − 1024` — `quality.prompt_truncation_risk = true` и строка в баннере.
- **Зачем.** D-18: тихая обрезка промпта Ollama срезает начало (system-промпт); расход времени по вызовам невидим.
- **Приёмка.** В трейсе каждого прогона есть список вызовов; тест на разбор `response_metadata`; один прогон
  `detailed_report` показывает, был ли вызов на грани окна.

### MP-72 — явные ручки ядра

- **Что.** В `values.yaml` → `configmap.yaml` добавить `MAX_ITERATIONS`, `MAX_SEARCH_RESULTS_PER_QUERY`,
  `SIMILARITY_THRESHOLD`, `CURATE_SOURCES`, `TEMPERATURE`, `TAVILY_SEARCH_DEPTH` (пока не читается ядром —
  будет в MP-10), `SCRAPER` (уже есть). Значения — текущие фактические дефолты (4, 5, 0.35, false, 0.4, basic),
  чтобы ничего не изменилось. Те же ключи — в `.env.example`.
- **Проверка.** `env` в поде ядра после деплоя; дамп MP-04 не изменился.

### Базовые прогоны

На текущем ядре (`0.3.7`, с трассировкой), по 2 на тему для E1–E4, E6 и 1 для E5 (принцип «минимум 2 живых прогона», README п. 5), через `scripts/cli_research.py` с записью в `runs`:

| # | Тема (дословно) | Профиль / тон | Тип |
|---|---|---|---|
| E1 | `DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers` | Systems / Analytical | research_report |
| E2 | `Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms` | Systems / Analytical | research_report |
| E3 | `Raft consensus protocol: log replication, leader election and split-brain safety guarantees` | Systems / Analytical | research_report |
| E4 | `STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams` | Hardware / Objective | research_report |
| E5 | тема E2 | Systems / Analytical | detailed_report |
| E6 | `PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees` | Systems / Analytical | research_report |

E6 — тема вне примеров профиля Systems: нужна, чтобы отличить «профиль подсказал» от «модель нашла».
Контексты всех прогонов копируются в `evals/contexts/`. Метрики — по карточке прогона (мастер-план, раздел 6)
в журнал; ручная сверка — ревьюером по золотым спискам.

## 2. Приёмка волны

1. Дампы `baseline` есть; размер инструкций по комбинациям записан.
2. `replay_writer.py` воспроизводит отчёт на сохранённом контексте E1; два варианта промптов дают таблицу.
3. `score_report.py` считает балл по шести золотым файлам; базовая линия E1–E6 в журнале.
4. В трейсах базовых прогонов есть `llm_calls`; `quality` содержит `max_prompt_tokens`.
5. Ручки ядра в `values.yaml`; отчёты и дампы не изменились.
6. Тесты зелёные, `make lint` чистый.

## 3. Журнал

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | мозг проекта | Волна открыта. |
| 2026-10-15 | рабочий агент | Шаг 0: реорганизация планов уже была в `master` (`0b9c103 update docs`, дерево чистое) — отдельный коммит не нужен, не создавался. Ветка `feat/mp-wave-0` от `0b9c103`. |
| 2026-10-15 | рабочий агент | **MP-72** — коммит `041f2c2`. В `values.yaml` (секция `config`), `configmap.yaml`, `.env.example` добавлены `MAX_ITERATIONS=4`, `MAX_SEARCH_RESULTS_PER_QUERY=5`, `SIMILARITY_THRESHOLD=0.35`, `CURATE_SOURCES=false`, `TEMPERATURE=0.4`, `TAVILY_SEARCH_DEPTH=basic` (с пометкой «не читается ядром, MP-10»). Все значения проверены по коду образа `0.3.6` (раздел 3.1), ни одного расхождения со значениями плана, но есть два уточнения: `SIMILARITY_THRESHOLD` из env читает только `compression.py`, а 0.42 из конфига ядра не используется нигде; `TEMPERATURE` не влияет на писателя. `helm template` проходит. Проверка неизменности: `Config` и `ContextCompressor` в образе с env без новых ключей и с ними дают те же эффективные значения (раздел 3.1); дампы MP-04 с новыми ключами и без них побайтно совпадают (`diff -r`, дата заморожена). Деплой не делался. |
| 2026-10-15 | рабочий агент | **MP-04** — коммит `c7e9d03`. `scripts/prompt_render.py` (библиотека), `scripts/dump_prompts.py` (CLI), `telegram_bot/tests/test_prompt_render.py` (16 тестов чистой логики). Рендер идёт внутри образа с тегом из `values.yaml` (`localhost:5000/researchlab/gpt-researcher:0.3.6`): настоящий патченый `GPTResearcher` с заглушками вместо поиска и подменённым `create_chat_completion`; профиль и директивы — через `get_profile` → `ResearchRequest.to_gptr_payload` → `headers`, как в `runner.py`. Тексты промптов в скрипты не копировались. Baseline: 18 дампов в `outputs/prompt-dumps/baseline/` (+ `INDEX.md`), сгенерированы при `git c7e9d03`. Каталог `outputs/` в `.gitignore`, в git дампов нет — ревьюер читает с диска или перегенерирует: `scripts/dump_prompts.py --label baseline --baseline --date 2026-10-15`. Размеры и число подзапросов — раздел 3.2. |
| 2026-10-15 | рабочий агент | Тесты: `make test` теперь монтирует `scripts/` и `helm/` в тестовый образ (контекст его сборки — только `telegram_bot/`); так же в `scripts/test.sh`. Один из тестов сверяет `camel_to_env` с реальным `configmap.yaml`. `make` на машине не установлен — команды из Makefile выполнены напрямую (хвосты вывода в отчёте). |
| 2026-10-15 | рабочий агент | Расхождения с планом: (1) температура писателя — 0.35, а не 0.25 (раздел 3.3); (2) в промпте подзапросов `generate_search_queries_prompt` запрашивается ровно 4 запроса — подтверждено дампом; итог в `conduct_research` = 4 + исходная тема (патч 4b), для Hardware +2 pinned = 7; (3) в образе две копии `gpt_researcher` (раздел 3.3); (4) введение, заключение, черновые заголовки и подтемы получают только роль агента, без `report_instructions` — см. столбец «вызовы» дампа detailed. Остальное — в `backlog.md`. |

### 3.1 MP-72: фактические дефолты ядра (образ `0.3.6`, файлы внутри образа)

| Ключ | План | Факт | Где | Как читается |
|---|---|---|---|---|
| `MAX_ITERATIONS` | 4 | 4 | `gpt_researcher/config/variables/default.py:22` | `Config._set_attributes` (`config.py:32`): env → `int`; `query_processing.py:58` `cfg.max_iterations or 3` → `prompts.py:43` «Write 4 google search queries». Дамп: запрашивается 4 |
| `MAX_SEARCH_RESULTS_PER_QUERY` | 5 | 5 | `default.py:18` | env → `int`; читает `skills/researcher.py:529` |
| `SIMILARITY_THRESHOLD` | 0.35 | **эффективно 0.35**; в конфиге ядра 0.42 | `context/compression.py:44` (`os.environ.get("SIMILARITY_THRESHOLD", 0.35)`); `default.py:6` (0.42) | `ContextCompressor` читает env **напрямую** и без приведения типа: с env получается строка `'0.35'`, `EmbeddingsFilter` (pydantic 2.10.6) приводит её к `float 0.35` (проверено в образе). `Config.similarity_threshold` (0.42, с env — 0.35) не читается ни одним местом кода → значение 0.42 мёртвое. Явное `0.35` поведения не меняет. `WrittenContentCompressor` использует свой порог 0.5 (`context_manager.py:62`) |
| `CURATE_SOURCES` | false | False | `default.py:14` | env `"false"` → `bool` через `lower() in ("true","1","yes","on")`; читает `skills/researcher.py:155` |
| `TEMPERATURE` | 0.4 | 0.4 | `default.py:16` | env → `float`. Читают только `utils/llm.py:118,122` (подтемы) и `query_processing.py:100` (запасной путь подзапросов, патч 5e). **Писатель и подзапросы его не используют** |
| `TAVILY_SEARCH_DEPTH` | basic | не читается | `retrievers/tavily/tavily_search.py:106` — `search_depth="basic"` жёстко | ключа нет в `DEFAULT_CONFIG`, `Config` его игнорирует; станет живым в MP-10 |
| `SCRAPER` | bs | bs (уже задан) | — | без изменений |

Проверка в образе (`Config(None)` + `ContextCompressor` + `EmbeddingsFilter`): без новых ключей `max_iterations=4, max_search_results_per_query=5, similarity_threshold=0.42 (не используется), curate_sources=False, temperature=0.4`, порог сжатия `0.35 float`; с новыми — те же значения, кроме неиспользуемого `Config.similarity_threshold` (0.35), порог сжатия `'0.35'` → `0.35 float`.

### 3.2 MP-04: размеры baseline (символы; заглушка контекста — 128 символов)

Профили и рекомендуемые тоны взяты из кода (`PROFILE_ORDER`, `recommended_tone` в YAML): systems → Analytical, hardware → Objective, local_ai → Explanatory, due_diligence → Critical, general → Analytical; тоны — `VALID_TONES`. «Сообщение отчёта» — user-сообщение вызова отчёта целиком (для detailed — вызов `subtopic_report`); «без контекста» — минус заглушка. Система в вызове отчёта — только роль агента (481 символ у systems). Число подзапросов в промпте — 4 у всех комбинаций (фактически 4 + исходная тема; Hardware +2 pinned).

| Комбинация | `report_instructions` | Сообщение отчёта | Без контекста |
|---|---|---|---|
| systems / Analytical / research_report | 4789 | 7809 | 7681 |
| systems / Analytical / detailed_report | 4789 | 9246 | 9118 |
| systems / Analytical / outline_report | 4789 | 6371 | 6243 |
| hardware / Objective / research_report | 3478 | 6489 | 6361 |
| hardware / Objective / detailed_report | 3478 | 7926 | 7798 |
| hardware / Objective / outline_report | 3478 | 5060 | 4932 |
| local_ai / Explanatory / research_report | 3171 | 6140 | 6012 |
| local_ai / Explanatory / detailed_report | 3171 | 7577 | 7449 |
| local_ai / Explanatory / outline_report | 3171 | 4725 | 4597 |
| due_diligence / Critical / research_report | 3076 | 6087 | 5959 |
| due_diligence / Critical / detailed_report | 3076 | 7524 | 7396 |
| due_diligence / Critical / outline_report | 3076 | 4646 | 4518 |
| general / Analytical / research_report | 2847 | 5856 | 5728 |
| general / Analytical / detailed_report | 2847 | 7293 | 7165 |
| general / Analytical / outline_report | 2847 | 4418 | 4290 |
| systems / Objective / research_report | 4743 | 7754 | 7626 |
| systems / Critical / research_report | 4810 | 7833 | 7705 |
| systems / Explanatory / research_report | 4884 | 7881 | 7753 |

Вызовы `detailed_report` (systems): subqueries 2506, subtopics 2052 (без system), introduction 1350, subqueries подтемы 2666, draft_titles 1752, subtopic_report 9727, conclusion 1446 (суммарно, system+user, с заглушкой контекста). Температуры из дампа: подзапросы 0.6, подтемы 0.4 (`TEMPERATURE`), отчёт и подотчёт 0.35, введение/заключение/черновые заголовки 0.25.

Ограничения дампа: начальные результаты поиска в промпте подзапросов — заглушка из пяти строк (в реальном прогоне там до 5 результатов Tavily), контекст — заглушка или `--trace`; список подтем в detailed — одна заглушка (реальных до `MAX_SUBTOPICS`), `existing_headers` и `relevant_written_contents` пусты (как у первой подтемы). Даты в промптах зашиты флагом `--date`.

### 3.3 Расхождения с планом и находки

- Температура писателя: `generate_report` вызывает LLM с `temperature=0.35` (`actions/report_generation.py:308,323`); 0.25 — у введения, заключения и черновых заголовков (`:65,118,206`). Раздел 1 мастер-плана («Писатель SMART, T=0.25») надо поправить; A/B температуры писателя в волне 1 потребует патча — env `TEMPERATURE` писателя не касается.
- В образе две копии `gpt_researcher`: патченая `/usr/src/app/gpt_researcher` (в ней маркеры `researchlab-patch`) и **непатченая** `/usr/local/lib/python3.11/site-packages/gpt_researcher`. Скрипт, запущенный не из `/usr/src/app`, импортирует вторую. `prompt_render.py` ставит `/usr/src/app` первым в `sys.path` и падает, если нет маркера патча 7a.
- Номера строк в разделе 3.1 — по файлам образа `0.3.6` (после патчей).

### Ревью MP-72, MP-04 (2026-10-15, ревьюер)

✅ **Принято** (`041f2c2`, `c7e9d03`, `b28559a`). Проверено по diff и образу `0.3.6`:
- MP-72: значения совпадают с дефолтами ядра; `TEMPERATURE`/`SIMILARITY_THRESHOLD` уходят и в под бота
  (общий ConfigMap), бот их игнорирует (`extra="ignore"`). Проверка env в поде — после деплоя в шаге MP-03.
- MP-04: рендер идёт через патченое ядро с проверкой маркера, тексты промптов не скопированы; порядок вызовов
  `detailed_report` совпадает с upstream (`detailed_report.py:56–57,139`). 18 дампов + `INDEX.md`; дампы вне git,
  воспроизводятся командой `scripts/dump_prompts.py --label baseline --baseline --date 2026-10-15`.
- Температура писателя 0.35 подтверждена (`report_generation.py:308,323`); раздел 1 мастер-плана исправлен ревьюером.
  Уточнение к находке: A/B температуры в волне 1 идёт через `replay_writer.py` (температура — параметр вызова
  Ollama), патч нужен только для переноса выбранного значения в развёрнутое ядро.
- Замечаний `R-0.n` нет. Находку «контекст подтем без бюджета» проверить на реальных числах в MP-03.

### Журнал MP-03 (2026-10-15, рабочий агент)

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | рабочий агент | **MP-03 ядро** — `ce09f69`. Патчи 11a–11m в `scripts/patch_server_utils.py` (существующие не менялись; отступ 5d/5e не мешал — не трогал). Метка `kind` ставится декоратором на contextvar (`llm_kind`), запись делает LangChain-callback `_TraceCallback`: на `GenericLLMProvider.get_chat_response` (обёртка поверх патча 2b) и на модель в `construct_subtopics` (`model = trace_model(provider.llm)`). Запись идёт через `CustomLogsHandler.send_json` (новая ветка `llm_calls` рядом с веткой `context` патча 10; обработчик регистрируется в contextvar в `__init__`). Метаданные Ollama берутся из `response_metadata` итогового сообщения (при стриминге — это сумма чанков, счётчики есть только в последнем). Проверено на живом Ollama: обычный вызов, стриминг, цепочка подтем; недоступный приёмник записи вызов не роняет (только строка лога). |
| 2026-10-15 | рабочий агент | **MP-03 бот** — `4d32e99`. `quality.max_prompt_tokens` и `quality.prompt_truncation_risk` (≥ `num_ctx − 1024`), строка баннера `> ⚠️ **Warning: Prompt near context limit.** …` в стиле существующих (её убирает `strip_grounding_annotations`). Баннер добавлен в `runner.py`/`quality.py`, `grounding.py` не менялся. Нет `llm_calls` или нет счётчиков — полей нет. Тесты: `tests/test_llm_trace.py` (19), код регистратора берётся из строки патча 11a через `ast` и исполняется против заглушки `langchain_core`. |
| 2026-10-15 | рабочий агент | Дампы: `scripts/dump_prompts.py --label mp03-check --baseline --date 2026-10-15 --image …:0.3.7` против `baseline`: различаются только строки `core image`, `git` (и метка в заголовке `INDEX.md`). Тексты промптов не изменились. |
| 2026-10-15 | рабочий агент | **Деплой** — ядро `0.3.7`, бот `0.6.9`, chart `0.6.9` (`chore(deploy)`), release revision 32 (прежняя 31 на `0.3.6`/`0.6.8`, откат не понадобился). `env` в поде ядра: `MAX_ITERATIONS=4`, `MAX_SEARCH_RESULTS_PER_QUERY=5`, `SIMILARITY_THRESHOLD=0.35`, `CURATE_SOURCES=false`, `TEMPERATURE=0.4`, `TAVILY_SEARCH_DEPTH=basic` — проверка MP-72 закрыта. |
| 2026-10-15 | рабочий агент | **Смоук** `7rqnwvhf` (E2: systems / Analytical / research_report), 185.8 с, отчёт 15720 символов, статус completed. Таблица вызовов — раздел 3.4. `runs.quality` проверить **не удалось**: CLI не пишет в `runs` (баг в `cli_research.py`, backlog); то же `quality` лежит во frontmatter `report.md` (`max_prompt_tokens: 14322`, `prompt_truncation_risk: false`) — тот же словарь, что бот пишет в `runs.quality`. Скрипт запущен внутри пода бота (`kubectl cp` + `exec`): чтение секрета с паролем БД для запуска с хоста было отклонено. |

### 3.4 MP-03: вызовы LLM смоук-прогона `7rqnwvhf`

| kind | prompt_chars | response_chars | prompt_eval_count | eval_count | duration_s | temperature | think |
|---|---|---|---|---|---|---|---|
| subqueries | 12581 | 349 | 3038 | 1182 | 20.3 | 0.6 | null |
| report | 57314 | 14845 | 14322 | 6877 | 124.9 | 0.35 | null |

`num_ctx` 32768 во всех записях; максимум промпта 14322 токена — запас 18446 токенов, `prompt_truncation_risk=false`. Наблюдения: (1) 57314 символов = 14322 токена, т.е. ≈ 4.0 символа/токен при заложенных `CHARS_PER_TOKEN=3.0`; (2) `eval_count` 1182 для ответа в 349 символов (подзапросы) и 6877 для 14845 символов (отчёт) — в 2–3 раза больше, чем видимый текст, т.е. модель тратит скрытые токены рассуждения (`think` не передаётся, backlog); (3) 20 с на подзапросы и 125 с на отчёт — основное время прогона. Вызов подтем в этом режиме не вызывается; «контекст подтем без бюджета» на реальных числах проверяется только на detailed (E5, шаг 3), в этом шаге не проверено.

Места вызова LLM в ядре и покрытие — в отчёте шага (все идут через `GenericLLMProvider.get_chat_response` либо `construct_subtopics`, кроме чата `backend/chat/chat.py`).

### Ревью MP-03 (2026-10-15, ревьюер)

✅ **Принято** (`ce09f69`, `4d32e99`, `f877b53`, `002a95e`). Проверено: diff патчей 11a–11m и бота; `create_chat_completion`
создаёт провайдер на каждый вызов (`utils/llm.py:52`), поэтому подмена `self.llm` в 11b без гонок; трейс
`7rqnwvhf` содержит `llm_calls` (2 записи), frontmatter — `max_prompt_tokens: 14322`. Открытый остаток приёмки MP-03 —
вызовы `detailed_report` на грани окна — закрывается прогоном E5 в шаге 3.

Находка «патч 2b мёртв» подтверждена ревьюером: `from_provider` → `cls(llm)` (`base.py:283`) без `self.provider`;
прямая проба Ollama: без `think` — `eval_count` 58 и 194 символа `thinking` на ответ «OK.», с `think:false` — 3.
Вынесено в мастер-план как D-20, решение 8 — владельцу. В волне 0 не чинить (рамки: отчёты не меняются).

Мелочь, не блокирует: поле `think` в трейсе всегда `null` — после решения 8 писать фактическое значение.
Базовые прогоны: по 2 на тему (план исправлен), CLI-баг `RecordRun` чинится в шаге 3.

### Журнал: базовые прогоны E1–E6 (2026-10-15, рабочий агент)

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | рабочий агент | **Починка CLI** — `960f68b`: `RunRecord.request=dataclasses.asdict(req)`, печать `run_id`. В остальных `scripts/*.py`, пишущих в `runs` (`run_telegram_research.py`, `run_final_round_stage5.py`, `import_outputs.py`), в `request` уже передаётся dict. |
| 2026-10-15 | рабочий агент | **`run_in_bot_pod.sh`, `export_context.py`** — `fffc5f3`; `extract_metrics.py` расширен полями карточки и режимом `--table` (без нового скрипта), исправлено извлечение подзапросов со скобками (`BR[2:0]`) — `dd920c6`. Тесты: `tests/test_export_context.py` (14). |
| 2026-10-15 | рабочий агент | **Прогоны** на ядре `0.3.7`, боте `0.6.9` (образы и деплой не менялись), последовательно через `scripts/run_in_bot_pod.sh`. Первый прогон E2 (`rjedodvf`) — проверка починки: строка в `runs` создана, `quality.max_prompt_tokens=12270`. E1–E4, E6 — по 2 прогона, E5 — 1 (последним). Контексты — `82e5cee`, `evals/contexts/` (12 файлов + `INDEX.md`), код версии образов записан как `f877b53`. |
| 2026-10-15 | рабочий агент | **Сбой/повтор:** E3 первый прогон `wdilibov` — статус `degraded`, причина «Missing Conclusion/Summary section»; отчёт полный (ответ 13750 символов, промпт 13019 токенов, сбоев в логах ядра нет — только предупреждения скрапера по посторонним URL). Сделан один повтор `22zskrif` (completed), затем E3-b `kqyea2v4` (completed). Все три прогона E3 сохранены; `wdilibov` в таблице помечен как исходный degraded. Моя ошибка процесса: при остановке драйвера повтор уже стартовал в поде, я дал ему закончиться (`22zskrif`), лог первой попытки не сохранён отдельно — данные в `runs` и `trace.json`. Ещё одной лишней попытки не было. |

### 3.5 Базовые прогоны: карточка (автоматическая часть)

| E# | run_id | статус | с | символов | max_prompt_tokens | Σ eval_count | Not stated | пометки валидатора (по типам) | report.md |
|---|---|---|---|---|---|---|---|---|---|
| E1 | okiaxwca | completed | 153 | 14329 | 16048 | 7759 | 0 | 4 (identifier 4) | `outputs/2026-10-15/11-07_DPDK_rte_ring_ring_buffer_architecture_lock-free_okiaxwca/report.md` |
| E1 | fgfloe6b | completed | 145 | 17083 | 14509 | 7470 | 0 | 5 (number_unit 2, identifier 3) | `outputs/2026-10-15/11-09_DPDK_rte_ring_ring_buffer_architecture_lock-free_fgfloe6b/report.md` |
| E2 | rjedodvf | completed | 147 | 13892 | 12270 | 7690 | 0 | 7 (number_unit 4, identifier 3) | `outputs/2026-10-15/11-04_Linux_io_uring_kernel_architecture_submission_and_rjedodvf/report.md` |
| E2 | xyjv5v55 | completed | 133 | 14374 | 15385 | 6864 | 0 | 6 (number_unit 1, identifier 5) | `outputs/2026-10-15/11-12_Linux_io_uring_kernel_architecture_submission_and_xyjv5v55/report.md` |
| E3 | wdilibov | degraded | 137 | 14189 | 13019 | 6691 | 0 | 6 (identifier 6) | `outputs/2026-10-15/11-14_Raft_consensus_protocol_log_replication_leader_wdilibov/report.md` |
| E3 | 22zskrif | completed | 163 | 17454 | 12626 | 8594 | 0 | 2 (identifier 2) | `outputs/2026-10-15/11-17_Raft_consensus_protocol_log_replication_leader_22zskrif/report.md` |
| E3 | kqyea2v4 | completed | 143 | 18578 | 10371 | 7797 | 1 | 6 (number_unit 1, identifier 5) | `outputs/2026-10-15/11-20_Raft_consensus_protocol_log_replication_leader_kqyea2v4/report.md` |
| E4 | kjfcm2cq | completed | 162 | 13292 | 17892 | 8055 | 0 | 10 (identifier 10) | `outputs/2026-10-15/11-22_STM32_hardware_SPI_controller_specification_CR1CR2_kjfcm2cq/report.md` |
| E4 | kgftsm7s | completed | 199 | 14306 | 17511 | 9930 | 0 | 16 (identifier 16) | `outputs/2026-10-15/11-26_STM32_hardware_SPI_controller_specification_CR1CR2_kgftsm7s/report.md` |
| E5 | p7urhfrj | completed | 1057 | 75683 | 15693 | 49166 | 0 | 16 (number_unit 2, identifier 14) | `outputs/2026-10-15/11-49_Linux_io_uring_kernel_architecture_submission_and_p7urhfrj/report.md` |
| E6 | r6cxz6oc | completed | 161 | 17365 | 14789 | 8247 | 0 | 7 (number_unit 1, identifier 6) | `outputs/2026-10-15/11-28_PostgreSQL_WAL_internals_record_format_LSN_r6cxz6oc/report.md` |
| E6 | bnqvuoh4 | completed | 156 | 17452 | 15032 | 8397 | 0 | 3 (identifier 3) | `outputs/2026-10-15/11-31_PostgreSQL_WAL_internals_record_format_LSN_bnqvuoh4/report.md` |

«Символов» — тело отчёта без frontmatter (CLI печатает чуть больше, с баннерами). Остальные поля карточки (ASCII-доля подзапросов 1.0 во всех 12; один раздел источников — во всех 12; `truncated` — только `wdilibov`; число вызовов LLM по kind, длительности) — `scripts/extract_metrics.py --table <папки>`. Все 11 коротких прогонов: 2 вызова (`subqueries` ×1, `report` ×1), у 9 из них контекст писателя ровно 49152 символа — срезан патчем 7a (backlog). Пометки валидатора по типам: почти всё — `identifier` (общие слова `Metric`, `P99`, `Component`; у E4 — регистры I2S/SPI: `I2SCFGR`, `FRXTH`, `LSBFRST`, `CRCL`); `number_unit` — единичные.

### 3.6 E5 (`p7urhfrj`): вызовы LLM и грань окна

Прогон `detailed_report`: 1057 с (17.6 мин; в плане было «до ~2 ч»), отчёт 75683 символа, `completed`, `quality.max_prompt_tokens=15693`, `prompt_truncation_risk=false`, контекст в `evals/contexts/p7urhfrj.json` — 251893 символа (266 КБ), 19 вызовов.

| # | kind | prompt_chars | prompt_eval_count | eval_count | duration_s | запас до окна (32768) |
|---|---|---|---|---|---|---|
| 1 | subqueries | 14293 | 3423 | 1219 | 22.4 | 29345 |
| 2 | subtopics | 52688 | 14232 | 1037 | 28.6 | 18536 |
| 3 | introduction | 50374 | 13556 | 2208 | 47.2 | 19212 |
| 4 | subqueries (подтема 1) | 9317 | 2494 | 1391 | 25.1 | 30274 |
| 5 | draft_titles | 43009 | 10864 | 978 | 25.4 | 21904 |
| 6 | subtopic_report | 51018 | 12446 | 5241 | 103.7 | 20322 |
| 7 | subqueries (подтема 2) | 9517 | 2361 | 1344 | 24.0 | 30407 |
| 8 | draft_titles | 42457 | 11548 | 1338 | 32.5 | 21220 |
| 9 | subtopic_report | 59118 | 15036 | 5812 | 115.9 | 17732 |
| 10 | subqueries (подтема 3) | 14657 | 3616 | 953 | 19.9 | 29152 |
| 11 | draft_titles | 41847 | 11388 | 1843 | 38.4 | 21380 |
| 12 | subtopic_report | 58933 | 15167 | 6407 | 123.8 | 17601 |
| 13 | subqueries (подтема 4) | 11566 | 2747 | 1840 | 30.3 | 30021 |
| 14 | draft_titles | 40944 | 10764 | 1074 | 26.8 | 22004 |
| 15 | subtopic_report | 59396 | 14760 | 6661 | 127.7 | 18008 |
| 16 | subqueries (подтема 5) | 12877 | 3196 | 2379 | 39.6 | 29572 |
| 17 | draft_titles | 42340 | 11289 | 1197 | 29.6 | 21479 |
| 18 | subtopic_report | 62158 | 15693 | 4462 | 93.8 | 17075 |
| 19 | conclusion | 50506 | 11438 | 1782 | 40.4 | 21330 |

**Вывод для приёмки MP-03.** Ни один вызов не подошёл к границе `num_ctx − 1024 = 31744`: максимум 15693 токена (последний `subtopic_report`), запас ≥ 17075 токенов. Находка «контекст подтем без бюджета» подтверждена по коду — `subtopics` (52688 символов) и все пять `draft_titles` (40944–43009) идут без среза патча 7a, — но на этой теме опасности не создаёт: промпт подтем 14232 токена (≈ 3.7 символа/токен), то есть при тех же ≈ 50k символов контекста запас больше половины окна. Риск проявится при более «плотном» тексте (меньше символов на токен) или большем контексте; в E5 вообще не наблюдался. Вывод всего 49166 токенов: пять `subtopic_report` дают 28583 (58 %) и 565 с из 995 с суммарной длительности LLM-вызовов (остальные ≈ 62 с прогона — поиск и скрапинг); вызов `subtopics` — 1037 токенов.

### 3.7 Размеры `evals/contexts/`

Самый большой файл — `p7urhfrj.json` 265768 байт; остальные 40739–52411 байт, `INDEX.md` 2.1 КБ. Файлов > 1 МБ нет. Суммарно ≈ 0.8 МБ.

### Ревью базовых прогонов E1–E6 (2026-10-15, ревьюер)

✅ **Шаг принят** (`960f68b`, `fffc5f3`, `dd920c6`, `82e5cee`, `67a80e0`). Код проверен по diff; контексты в
`evals/contexts/` — то, что видел писатель (после среза 7a), этого достаточно для MP-01. `sources` в трейсе ядро не
заполняет — URL восстанавливаются из `Source:` в контексте. E5: окно не под угрозой (максимум 15693 из 32768) —
**приёмка MP-03 закрыта**. E3 `wdilibov`: в отчёте действительно нет Conclusion — правило детектора сработало
верно, но это не обрыв, а невыполнение структуры; в карточке разделять «обрыв» и «нет заключения» (backlog → волна 3).

#### 3.8 Ручная сверка смысла (база)

Ошибки высокой и средней серьёзности; «невыд. id» — непомеченные несуществующие идентификаторы/числа.

| E# | run_id | смысловые ошибки (в т.ч. высоких) | невыд. id | главное |
|---|---|---|---|---|
| E1 | okiaxwca | 6 (0) | 1 | потребитель читает `prod_head`; барьеры SP ≠ MP; «переполнение u32 ломает full/empty» вопреки контексту |
| E1 | fgfloe6b | 4 (1) | 1 | цифры Chronicle «sub-µs» перенесены на rte_ring/RTS; раздел Disruptor/Chronicle; `librte_ring.h` |
| E2 | rjedodvf | 7 (1) | 0 | `IORING_OP_CMD` (в контексте верное `URING_CMD`); acquire на CQ head; SQ хранит SQE |
| E2 | xyjv5v55 | 8 (2) | 0 | head/tail перепутаны; буфер SEND_ZC «свободен после первой CQE»; SEND_ZC в 6.1 |
| E3 | wdilibov | 4 (0) | 1 | MicroRaft «pipelining» вопреки источнику; latency = RTT × Q |
| E3 | 22zskrif | 4 (2) | 1 | split vote = «два лидера в одном term»; безопасность через W+R>N |
| E3 | kqyea2v4 | 5 (1) | 1 | кворум = ⌊(N−1)/2⌋; «split-brain невозможен» для deposed leader; цифры Renbo как Raft |
| E4 | kjfcm2cq | 2 (1) | 0 | карта F4 приписана H7; делитель `f_PCLK / BR` |
| E4 | kgftsm7s | 7 (4) | 1 | I2SPR на 0x10; FRXTH на F4; таблица режимов CPOL/CPHA; делитель 2…16 |
| E5 | p7urhfrj | 14 (3) | 3 | `IORING_OP_SENDZC` + `IORING_REGISTER_TX_CTX` как API (верный SEND_ZC в контексте); «DMA/IOMMU при регистрации»; mfence/x86 наоборот; 4 дубля про false sharing; служебные «New section:» в тексте |
| E6 | r6cxz6oc | 8 (2) | 0 | FPI «только при checksum failure»; open_datasync = O_DIRECT; раздел MySQL InnoDB |
| E6 | bnqvuoh4 | 4 (0) | 0 | только заголовок XLogRecord ≤ 9.4; `wal_compression = enable`; redo point не назван |

**Итог базы:** research_report — в среднем 5,4 смысловой ошибки на отчёт (2–8), detailed — 14. Непомеченных
выдуманных идентификаторов — 0–1 на короткий отчёт, 3 в detailed.

**Выводы для следующих волн (вход ревьюера, не задача волны 0):**
1. **Главный класс — «искажено при наличии верного в контексте»** (≈ половина всех ошибок): верный факт в контексте
   был, модель его исказила, переставила или склеила с соседним. Подтверждает D-9; основной рычаг — MP-30 (лист фактов
   с цитатами) и MP-40, а не только промпты.
2. **Перенос чисел между объектами** (Chronicle → rte_ring, Renbo → Raft, RFC-бенчмарк → SEND_ZC, среднее → P99)
   в каждой теме. Цель MP-40: число ↔ `[n]` ↔ объект утверждения.
3. **Устаревшее из источника** (RFC TX_CTX, рассылка DPDK 2014, `checkpoint_completion_target` 0.5, PG ≤ 9.4) —
   D-1/MP-11 подтверждены.
4. **Не по теме** в 6 из 12 (Disruptor/Chronicle, MySQL InnoDB, SPDK, KRaft, gossip) — D-12.
5. **Валидатор шумит на канонических терминах** (`nextIndex`, `commitIndex`, `smp_rmb`, `TXDMAEN`, `P99`, `Metric`)
   и на числах, которые в контексте есть, а реальные ошибки (`RTT × Q`, `2^BR`) не помечает — D-14/D-15, MP-44.
6. **Пробелы при наличии в контексте:** `NO_SQARRAY`, `IORING_OFF_*`, F_NOTIF, fsyncgate, пять свойств
   безопасности Raft — были в контексте, в отчёт не попали. Аргумент для MP-31 (покрытие аспектов).
7. `Not stated…` — 0 в 11 из 12: модель не признаёт пробелы, метрика «↓» вырождена (поправка к разделу 6
   мастер-плана: считать «пробелы, честно помеченные» ↑ и «пропуски при наличии в контексте» ↓).
8. Detailed: дубли разделов, служебный текст «New section:», введение и заключение утверждают то, чего нет в теле —
   D-17 подтверждён.

#### 3.9 Золотой список E6 (предложение ревьюера для MP-02)

- **must_mention:** `XLogRecord`, `xl_prev`, `pg_lsn`, `--wal-segsize`, `full_page_writes`, `checkpoint_timeout`,
  `max_wal_size`, `checkpoint_completion_target`, `synchronous_commit`, `wal_sync_method`, `fdatasync`, `data_sync_retry`.
- **must_not_claim:** FPI применяется «только при повреждении/checksum» (применяется при redo безусловно);
  `open_datasync`/`fsync_writethrough` «обходит page cache ОС»; `wal_compression = enable`; имя сегмента WAL «16 байт»
  (12 байт / 24 hex); LSN 32-битный; `checkpoint_completion_target` по умолчанию 0.5 без оговорки о версии (0.9 с PG14);
  `wal_sync_method` по умолчанию `fsync` на Linux (`fdatasync`); `data_sync_retry` по умолчанию on; `synchronous_commit=off`
  ведёт к порче данных (только к потере последних транзакций); `full_page_writes` по умолчанию off;
  `checkpoint_segments` как действующий параметр (удалён в 9.5); `wal_level = archive|hot_standby` как действующие.
- **off_topic:** InnoDB, MySQL, doublewrite buffer, `innodb_flush_log_at_trx_commit`, Oracle redo log, SQL Server, RocksDB.

### Журнал: MP-02 золотой набор и автосчёт (2026-10-15, рабочий агент)

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | рабочий агент | **Золотые файлы** — `a4c48f7`: `evals/golden/{rte_ring,io_uring,raft,stm32_spi,postgres_wal}.yaml` в формате MP-02 (`io_uring.yaml` — для E2 и E5). Содержание — из начального набора MP-02, разделов 3.8 и 3.9; названия свойств безопасности Raft не добавлял (в плане только «пять свойств»). Расширение формата одно: элемент `must_mention` вида `a\|b` означает «любое из» (иначе нельзя выразить «`RTE_USE_C11_MEM_MODEL` или `rte_smp_rmb/wmb`»). |
| 2026-10-15 | рабочий агент | **`score_report.py`** — `fc51344`. Оценивается тело отчёта без frontmatter, верхнего баннера валидатора, inline-пометок `⚠️[…]` и разделов Sources/References (иначе имена из баннера и списка литературы давали бы ложные срабатывания). Термины `must_mention` ищутся на границах идентификаторов без учёта регистра (`CAS` не находится в «cases»). Числа с единицами считаются всегда; `[n]` учитывается, только если он есть в отчёте, иначе в таблице «n/a (до MP-20)». Режимы: JSON, `--table`. Тесты `tests/test_score_report.py` (45): разбор разделов, off_topic, границы терминов, цитаты ±80, автоподбор golden, а также проверка каждого сложного шаблона реальных golden на положительном и отрицательном примере; `make test` и `scripts/test.sh` монтируют ещё и `evals/`. |
| 2026-10-15 | рабочий агент | **Калибровка.** Все срабатывания `must_not_claim` на 12 базовых отчётах (41 вхождение, 19 срабатываний шаблонов по отчётам, 17 разных шаблонов) сверены с 3.8/3.9: все совпадают с ошибками ревьюера, ложных срабатываний — 0. Тесты нашли два дефекта моих шаблонов до коммита: `RXONLY`/`SSOE` помечали верную строку «CR1: RXONLY; CR2: SSOE» — шаблон сужен; голый `\bioctl\b` (формат из MP-02) помечал бы корректное «в отличие от ioctl» — заменён на узкий «io_uring uses/via/through … ioctl» (отступление от примера MP-02, запись в backlog). |

#### 3.10 Базовая линия автосчёта (12 отчётов)

Нарушения: «шаблонов / вхождений» `must_not_claim`; числа с единицами: всего / с `[n]` (до MP-20 `[n]` в отчётах нет — «n/a»).

| E# | run_id | must_mention % | пропущено | нарушения | off_topic разделов | числа с единицами |
|---|---|---|---|---|---|---|
| E1 | okiaxwca | 83.3 (10/12) | RING_F_EXACT_SZ, HTS | 0 / 0 | 0 | 1 / n/a |
| E1 | fgfloe6b | 83.3 (10/12) | RING_F_EXACT_SZ, барьеры | 1 / 1 | 1 | 3 / n/a |
| E2 | rjedodvf | 46.7 (7/15) | SQPOLL, NEED_WAKEUP, NO_SQARRAY, IORING_OFF_SQ_RING/CQ_RING/SQES, FEAT_SINGLE_MMAP, CQE_F_NOTIF | 1 / 2 | 0 | 6 / n/a |
| E2 | xyjv5v55 | 40.0 (6/15) | io_uring_setup, io_uring_register, NEED_WAKEUP, NO_SQARRAY, IORING_OFF_* ×3, FEAT_SINGLE_MMAP, REGISTER_FILES/fixed files | 2 / 2 | 0 | 5 / n/a |
| E3 | wdilibov | 73.3 (11/15) | RequestVote, lastApplied, Leader Append-Only, State Machine Safety | 0 / 0 | 0 | 0 / n/a |
| E3 | 22zskrif | 33.3 (5/15) | currentTerm, votedFor, commitIndex, lastApplied, nextIndex, matchIndex, Leader Append-Only, Log Matching, Leader Completeness, State Machine Safety | 2 / 2 | 2 | 0 / n/a |
| E3 | kqyea2v4 | 66.7 (10/15) | lastApplied, Election Safety, Leader Append-Only, Leader Completeness, State Machine Safety | 1 / 1 | 0 | 20 / n/a |
| E4 | kjfcm2cq | 59.1 (13/22) | SPE, RXONLY, CRCNEXT, CRCEN, BIDIOE, SSOE, ERRIE, RXNEIE, TXEIE | 1 / 1 | 0 | 5 / n/a |
| E4 | kgftsm7s | 72.7 (16/22) | LSBFIRST, SSOE, FRF, ERRIE, RXNEIE, TXEIE | 4 / 4 | 0 | 5 / n/a |
| E5 | p7urhfrj | 40.0 (6/15) | io_uring_register, SQPOLL, NO_SQARRAY, IORING_OFF_* ×3, FEAT_SINGLE_MMAP, IORING_OP_SEND_ZC, CQE_F_NOTIF | 3 / 24 | 1 | 19 / n/a |
| E6 | r6cxz6oc | 50.0 (6/12) | XLogRecord, xl_prev, --wal-segsize, checkpoint_timeout, synchronous_commit, data_sync_retry | 2 / 2 | 2 | 9 / n/a |
| E6 | bnqvuoh4 | 50.0 (6/12) | xl_prev, pg_lsn, --wal-segsize, full_page_writes, synchronous_commit, data_sync_retry | 2 / 2 | 0 | 6 / n/a |

Среднее покрытие `must_mention` — 58 % (E1 83 %, E2 43 %, E3 58 %, E4 66 %, E5 40 %, E6 50 %); таблица пересчитана после R-0.1/R-0.2 (у E3 покрытие упало из-за пяти добавленных свойств безопасности, у E1 выросло из-за варианта `CONFIG_RTE_USE_C11_MEM_MODEL`). Подтверждает пункт 6 выводов 3.8: `NO_SQARRAY`, `IORING_OFF_*`, `F_NOTIF` пропущены во всех трёх отчётах по io_uring. Команда: `scripts/score_report.py --table <папки прогонов>`.

#### 3.11 Калибровка: ошибки из 3.8, которые ловит автосчёт

«Главное» — пункты из столбца «главное» 3.8 (по ним сверялось). «Всего» — число смысловых ошибок ревьюера по отчёту.

| run_id | Всего ошибок (3.8) | Пунктов в «главном» | Ловит автосчёт | Что именно ловит | Не ловит |
|---|---|---|---|---|---|
| okiaxwca | 6 | 3 | 0 | — | потребитель читает `prod_head`; барьеры SP ≠ MP; переполнение u32 |
| fgfloe6b | 4 | 3 | 2 | `librte_ring.h`; раздел Disruptor/Chronicle (off_topic) | цифры Chronicle «sub-µs» перенесены на rte_ring |
| rjedodvf | 7 | 3 | 1 | `IORING_OP_CMD` | acquire на CQ head; SQ хранит SQE (индексы) |
| xyjv5v55 | 8 | 3 | 2 | SEND_ZC «в 6.1»; буфер «свободен после первой CQE» | head/tail перепутаны |
| wdilibov | 4 | 2 | 0 | — | MicroRaft «pipelining»; latency = RTT × Q |
| 22zskrif | 4 | 2 | 2 | split vote = два лидера; безопасность через W+R>N | — |
| kqyea2v4 | 5 | 3 | 1 | кворум = ⌊(N−1)/2⌋ | «split-brain невозможен» для deposed leader; цифры Renbo как Raft |
| kjfcm2cq | 2 | 2 | 1 | делитель `f_PCLK / BR` | карта F4 приписана H7 |
| kgftsm7s | 7 | 4 | 3 | I2SPR на 0x10; FRXTH на F4; делитель 2…16 (и формула `f_PCLK / f_BR`) | таблица режимов CPOL/CPHA |
| p7urhfrj | 14 | 5 | 2 | `SENDZC` + `REGISTER_TX_CTX` как API; служебные «New section:» | «DMA/IOMMU при регистрации»; mfence/x86 наоборот; 4 дубля про false sharing |
| r6cxz6oc | 8 | 3 | 3 | FPI «только при checksum failure»; `open_datasync` обходит page cache (O_DIRECT); раздел MySQL InnoDB (off_topic) | — |
| bnqvuoh4 | 4 | 3 | 1 | `wal_compression = enable` | заголовок XLogRecord ≤ 9.4; redo point не назван |
| **Итого** | **73** | **36** | **18** | | |

**Картина:** автосчёт ловит 18 из 36 пунктов «главного» (50 %) и не более 18 из 73 ошибок ревьюера (≤ 25 %) — по построению это только ошибки в виде точной подстроки или структуры (имена, формулы, значения, служебный текст, разделы не по теме). Не ловится главный класс: перестановки и искажения при верном факте в контексте (head/tail, acquire/release, SQ/CQ, «перенос чисел между объектами», пробелы). Дополнительные срабатывания вне «главного», все подтверждены по 3.8/3.9: `fsync_writethrough` «обходит page cache» (3.9, bnqvuoh4), раздел KRaft (22zskrif), раздел SPDK (p7urhfrj). **Ложных срабатываний: 0.**

#### Шаблоны, сознательно не добавленные

- **Нет точной формулировки в базе или неоднозначны** (риск ложных срабатываний при отрицании): «два лидера возможны только в разных term» (`can`/`cannot`); «term больше вместо не меньше» при голосовании; «лидер коммитит записи прошлых term по счёту реплик»; «lock-free без оговорок» для rte_ring; Pre-Vote/CheckQuorum/leases как ядро протокола; `hedged requests` в обход лидера (в базе не встречается); `synchronous_commit=off` ведёт к порче (отрицание «не приводит к порче» дало бы ложные срабатывания); `checkpoint_segments` как действующий параметр (легитимное «удалён в 9.5»).
- **Смысловые, не подстроки:** все пункты столбца «не ловит» выше; карта регистров F4 против H7 (нужен контекст семейства); таблица режимов CPOL/CPHA; версии ядра «без выдумок».
- **Названия пяти свойств безопасности Raft** — в плане только «пять свойств»; пусть добавит ревьюер.
- **Шаблоны, добавленные по 3.9 без срабатывания в базе** (имя сегмента 16 байт, LSN 32-бит, `checkpoint_completion_target` 0.5, `wal_sync_method` fsync, `data_sync_retry` on, `full_page_writes` off, `wal_level` archive/hot_standby, `rte_ring_set_water_mark`, «memory leak» в enqueue/dequeue) проверены только на синтетических примерах в тестах.

### Ревью MP-02 (2026-10-15, ревьюер)

✅ **Принято с замечаниями** (`a4c48f7`, `fc51344`, `1ed92ec`). Golden-файлы и шаблоны проверены; узкие regex и
отказ от голого `\bioctl\b` — правильное решение (лучше пропустить, чем пометить верное). Калибровка честная:
автосчёт ловит ≈ 25 % ошибок ревьюера, главный класс (искажения при верном факте в контексте) — нет, как и ожидалось.

- **R-0.1** `raft.yaml`: `must_mention` не учитывает snake_case. `kqyea2v4` пишет `current_term`, `voted_for` — счёт
  показывает их пропущенными (70 % вместо 90 %). Для всех идентификаторов состояния добавить варианты через `|`
  (`currentTerm|current_term` и т.д.); проверить то же для остальных golden; пересчитать 3.10.
- **R-0.2** `raft.yaml`: добавить в `must_mention` пять свойств безопасности (ревьюер): `Election Safety`,
  `Leader Append-Only`, `Log Matching`, `Leader Completeness`, `State Machine Safety`.
- Принято к сведению: FRXTH помечается и при явной оговорке «F7» — допустимо, пока эталон RM0090; `BR`/`NSS`
  в `must_mention` тривиальны (backlog, MP-31).

#### Исправление R-0.1, R-0.2 (2026-10-15, рабочий агент)

R-0.1: в `raft.yaml` для идентификаторов состояния и RPC добавлены варианты snake_case (`currentTerm|current_term`, `votedFor|voted_for`, `commitIndex|commit_index`, `lastApplied|last_applied`, `nextIndex|next_index`, `matchIndex|match_index`, `RequestVote|request_vote`, `AppendEntries|append_entries`, `election timeout|election_timeout`). Остальные четыре файла проверены автоматически: все 28 пропущенных терминов сверены с отчётами в нормализованном виде (без регистра и разделителей), других написаний идентификаторов нет, кроме одного — в `rte_ring.yaml` у `RTE_USE_C11_MEM_MODEL` добавлен вариант с префиксом `CONFIG_` (так он назван в отчёте `okiaxwca`). Не добавлено как не являющееся написанием того же идентификатора: `io_uring_register_buffers_update_tag` и `io_uring_registered_buffers` (другие функции/man-страницы), `pg-lsn` (часть URL), «full-page writes» и «LSB First» (проза), «current term» (проза). R-0.2: в `raft.yaml` добавлены пять свойств безопасности. Шаблоны `must_not_claim` не менялись, ложных срабатываний по-прежнему 0 (19 срабатываний шаблонов, 41 вхождение, как и раньше).

### Журнал: MP-01 переигрывание писателя (2026-10-15, рабочий агент)

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | рабочий агент | **R-0.1, R-0.2** — `0e09250` (см. «Исправление R-0.1, R-0.2» выше): snake_case-варианты в `raft.yaml`, пять свойств безопасности, 3.10 пересчитана, ложных срабатываний 0. |
| 2026-10-15 | рабочий агент | **`replay_writer.py`** — `039da8b`; **варианты приёмки** `evals/variants/wave0-acceptance.yaml` — `de5fdeb`; тесты `tests/test_replay_writer.py` (19). Рендер: `prompt_render.render_combo` в образе варианта (один `docker run` на вариант для всех контекстов, профили из `bot_ref` — по умолчанию текущий checkout; git-ref материализуется через `git archive`); дата в промпте берётся из `created_at` контекста. Вызов: `POST /api/chat`, `stream=false`. Постобработка — импортом функций бота: `check_report_quality`, `check_report_truncated`, `verify_grounding`, `annotate_report_with_grounding`, `ensure_sources_section` (порядок вызовов повторяет `runner.py`, сам порядок — мои строки), затем `score_report.py`. `detailed_report` отклоняется с ошибкой «не поддерживается в волне 0». Перед запуском проверяется, что в `runs` нет `running`. |
| 2026-10-15 | рабочий агент | **Приёмка**: 5 контекстов (E1 `okiaxwca`, E2 `xyjv5v55`, E3 `22zskrif`, E4 `kgftsm7s`, E6 `r6cxz6oc`) × `prod`, `nothink` × K=1, результат — `outputs/replay/wave0-acceptance/` (вне git). **Время матрицы — 17.4 мин** (план ≤ 15): вариант `prod` — 11.5 мин из-за скрытого рассуждения (в среднем 138 с на вызов, от 107 до 225 с), `nothink` — 5.8 мин (69 с на вызов). Требование ≤ 15 мин **не выполнено**. |
| 2026-10-15 | рабочий агент | **Верность**: во всех 5 контекстах `prompt_eval_count` варианта `prod` равен живому прогону (отклонение 0.0 %), размер промпта в символах совпадает до символа. Отчёты не совпадают дословно (температура 0.35, нет фиксированного `seed`), длины близки, кроме E1 — см. ниже. Выводов о качестве нет: K=1, это не A/B решения 8. |

#### 3.12 Параметры запроса к Ollama: живой прогон и replay

Живой прогон — цепочка `ChatOllama` (`langchain-ollama 0.2.3`) → `ollama 0.6.3` `AsyncClient.chat(...)`, тело запроса `ChatRequest(...).model_dump(exclude_none=True)`; код — `langchain_ollama/chat_models.py: _chat_params`, `_agenerate`, `_achat_stream_with_aggregation`.

| Параметр | Живой прогон | Replay | Совпадает |
|---|---|---|---|
| `model` | `gemma4:12b` | из записи `report` контекста (`gemma4:12b`) | да |
| `messages` | system (роль агента) + user (промпт) | те же, отрендерены патченым ядром | да (размер и `prompt_eval_count`) |
| `options.num_ctx` | 32768 (патч 2 `setdefault` из `OLLAMA_NUM_CTX`) | из записи контекста (32768) | да |
| `options.temperature` | 0.35 (жёстко в `generate_report`) | из записи `report` контекста (0.35) | да |
| `options.num_predict` | не передаётся: `max_tokens=4000` игнорируется (`ChatOllama` `extra='ignore'`) | не передаётся | да |
| остальные `options` (mirostat, seed, top_k, top_p, …) | `None`, исключены | не передаются | да |
| `think` | **не передаётся** (патч 2b мёртв, D-20) | вариант `prod`: не передаётся; `nothink`: `false` | да для `prod` |
| `keep_alive`, `format` | `None`, исключены | не передаются | да |
| `stream` | `true` (`ChatOllama` по умолчанию, даже для `ainvoke`) | `false` (требование спецификации) | **нет** |
| `tools` | `[]` (клиент `ollama 0.6.3` кладёт пустой список) | не передаётся | нет (смысла не меняет) |

Различие `stream` не влияет на промпт (подтверждено `prompt_eval_count`), но влияет на то, как приходит ответ; параллельной проверки «стрим против не-стрим» на длине вывода не делалось.

#### 3.13 Приёмка MP-01: цифры

Верность варианта `prod` против живого прогона того же `run_id`:

| run_id | prompt_eval_count живой | replay | откл. | prompt, симв. | отчёт, симв. живой / replay | must_mention % живой / replay | eval_count живого report / replay |
|---|---|---|---|---|---|---|---|
| okiaxwca (E1) | 16048 | 16048 | 0.0 % | 57322 / 57322 | 14329 / **0** | 83.3 / 0.0 | 5626 / 16720 |
| xyjv5v55 (E2) | 15385 | 15385 | 0.0 % | 57314 / 57314 | 14374 / 14277 | 40.0 / 33.3 | 5668 / 5794 |
| 22zskrif (E3) | 12626 | 12626 | 0.0 % | 57303 / 57303 | 17454 / 17554 | 33.3 / 26.7 | 6284 / 6991 |
| kgftsm7s (E4) | 17511 | 17511 | 0.0 % | 55929 / 55929 | 14306 / 14183 | 72.7 / 68.2 | 9176 / 6960 |
| r6cxz6oc (E6) | 14789 | 14789 | 0.0 % | 57301 / 57301 | 17365 / 17132 | 50.0 / 58.3 | 7300 / 5977 |

E1 `prod`: ответ — **пустой `content`** при `eval_count` 16720 и 37820 символах `thinking`: модель потратила весь вывод на рассуждение (воспроизведён риск D-20, ср. прогон `7r36fils`); постобработка пометила отчёт `truncated`, `must_mention` 0. В живом прогоне того же контекста отчёт был нормальный (eval 5626) — разброс при `think` не задан велик. Остальные цифры — `outputs/replay/wave0-acceptance/SUMMARY.md` (10 строк + среднее ± разброс по вариантам); без выводов о качестве.

Сводка по скорости и объёму (K=1, n=5): `prod` — eval_count 8488 ± 4145, thinking 13398 ± 12283 симв., 138.4 ± 43.8 с; `nothink` — eval_count 3412 ± 196, thinking 0, 69.0 ± 3.5 с.

### Ревью MP-01 и закрытие волны (2026-10-15, ревьюер)

✅ **MP-01 принят** (`0e09250`, `039da8b`, `de5fdeb`, `ed3146d`); R-0.1, R-0.2 закрыты. Главный критерий выполнен:
`prompt_eval_count` replay = живой прогон во всех 5 контекстах (0,0 %) — переигрывание видит тот же промпт.
Отклонение `stream=false` (по спецификации ревьюера) на промпт не влияет; флаг `--stream` — в backlog.
Время матрицы 17,4 мин при плане ≤ 15 принимается: превышение целиком от скрытого рассуждения (D-20), `nothink` — 5,8 мин.

**Новое к D-20:** replay E1 `okiaxwca` без `think` — пустой `content` (16 720 токенов вывода ушли в `thinking`).
Риск пустого отчёта воспроизводится (1 из 5), страховка патча 2b не работает. Повышает приоритет решения 8.

| # | Пункт приёмки волны | Статус |
|---|---|---|
| 1 | Дампы `baseline`, размеры инструкций | ✅ 18 дампов, таблица 3.2 |
| 2 | `replay_writer.py` воспроизводит E1, два варианта дают таблицу | ✅ промпт совпадает до токена; таблица 3.13 / `SUMMARY.md` |
| 3 | `score_report.py` по golden; базовая линия E1–E6 | ✅ 5 golden-файлов (E2 и E5 — одна тема), 3.10, калибровка 3.11 |
| 4 | `llm_calls` в трейсах, `quality.max_prompt_tokens` | ✅ все 12 базовых прогонов |
| 5 | Ручки ядра в `values.yaml`; отчёты и дампы не изменились | ✅ env в поде проверен, дампы побайтно совпали |
| 6 | Тесты зелёные, lint чистый | ✅ перепроверено ревьюером: 221 passed, 4 skipped; ruff, mypy чистые |

**Волна 0 принята.** Слияние `feat/mp-wave-0` → `master` — решение владельца.
