# Волна 0 — измерение

Цель: до любых правок промптов и ядра получить инструменты, которые делают каждое последующее изменение
измеримым и воспроизводимым. Ветка `feat/mp-wave-0`. Состояние: **открыта, не начата.**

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
  Ollama), патч нужен только для переноса выбранного значения в прод.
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
