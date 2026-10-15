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

На текущем ядре, по 1 на тему (≈ 20 минут суммарно), через `scripts/cli_research.py` с записью в `runs`:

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
