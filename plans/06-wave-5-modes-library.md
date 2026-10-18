# Волна 5 — режимы и библиотека первоисточников

Цель: документы владельца становятся первым источником, Hardware-прогоны идут по reference manual, двухчасовой
Detailed заменяется цепочкой коротких углублений, превью в Telegram становится карточкой отчёта.
Состояние: **в работе** с 2026-10-17. Волны 0–4 закрыты (3, 2.1 и 4 — с замечаниями, долги D-1..D-4 в `backlog.md`).

### 0.1. Порядок и правила (ревьюер, 2026-10-17)

- Порядок: MP-60 → MP-61 → MP-62 → MP-51 → MP-53 → MP-43 → MP-50 → MP-52.
- Проверки по ходу — по записям А3 (`SEARCH_CACHE=replay`) и офлайн, Tavily 0. Живая серия — только на приёмке.
- Tavily ≈ 918 из 1000: живой приёмки на остатке не хватит. На 1000 — стоп и доклад владельцу (переход на pay-as-you-go).
- Документы библиотеки (RM0090 и т. п.) кладёт владелец (решение 3). Код и тесты до их появления — на синтетических PDF/MD.

## 0. Рамки

**Можно менять:** патч 4f и загрузчик документов ядра, `models.py`, `handlers/`, `keyboards.py`, `delivery.py`,
`progress_view.py`, `store.py` (без миграции: `parent_run_id` в `request` JSONB), `my-docs/` структура,
`library.yaml`, тесты.

## 1. Пункты

### MP-60 — P34: большие PDF в «Моих документах»

- **Проблема.** Документ больше бюджета (≈ 49k символов — типичный reference manual) сейчас режется на куски до
  1500 символов и отбирается проверкой `текст in результат поиска`, а поиск ядра режет заново по 1000 — куски
  1000–1500 не находятся никогда; при пустом отборе берётся начало документа (оглавление). У PDF нет
  Markdown-заголовков.
- **Как.** В патче 4f: разделы PDF по оглавлению (PyMuPDF `get_toc`) или по строкам вида
  «28.5.1 SPI control register 1 (SPI_CR1)»; чанки ≤ 1000 символов с «крошками» раздела; отбор по собственным
  эмбеддингам (`nomic-embed-text`) по id чанка, не по подстроке; порог из MP-22; бюджет целыми чанками (MP-21).
- **Приёмка.** Настоящий RM0090 (PDF): в контекст попадает глава SPI с заголовками регистров; прогон по теме E4
  с документом даёт биты в своих регистрах; тест на разбор оглавления.

### MP-61 — режим `hybrid`

- **Как.** В enum ядра `hybrid` есть; проверить ветку в `researcher.py` (документы + веб). Бот: источник
  «📁+🌐 Документы и интернет» → `report_source=hybrid`. Чанки документов — `Tier: primary`, первыми в контексте
  (MP-21), с номерами `[1..k]`.
- **Приёмка.** Прогон с документом + веб: документ цитируется первыми номерами, веб — после; веб-источники не
  вытесняют документ из бюджета.

### MP-62 — библиотека первоисточников

- **Структура.** `my-docs/library/<вендор-или-проект>/<файл>` + `my-docs/library.yaml`:
  ```yaml
  - match: [STM32F4, STM32F407, STM32F405]
    files: [st/RM0090_rev19_ch28_SPI.pdf]
    version: "RM0090 Rev 19"
  - match: [DPDK, rte_ring]
    files: [dpdk/prog_guide_24.11_ring_lib.md]
    version: "24.11"
  ```
- **Как.** Бот по токенам темы (регистронезависимо, целые слова) находит совпадения и подключает файлы как `local`
  документы, переключая прогон в `hybrid`; в карточке — «Library: RM0090 Rev 19». Владелец курирует библиотеку
  вручную (решение 3); файлы в git не хранятся (`.gitignore`), `library.yaml` — хранится.
- **Приёмка.** На E4 без ручной загрузки в контексте есть глава SPI из RM0090; непомеченных выдуманных битов — 0.

### MP-51 — карточка отчёта

- **Превью в Telegram** вместо абзаца «Conclusion»: 3–5 ключевых выводов (из `## Conclusion`, первые пункты),
  `Not in sources` (список из `## Coverage`), покрытие аспектов (`covered/partial/not`: n/n/n), источники по
  ярусам (primary/secondary/community), устаревшие `[n]`, сводка судьи (`unsupported: k`), библиотека,
  длительность. Файл `report.md` — как сейчас.
- **Приёмка.** Превью умещается в одно сообщение Telegram и содержит все поля; запасной plain-text путь работает.

### MP-50 — углубления вместо Detailed

- **Как.** После summary модель (в том же вызове писателя или коротким FAST-вызовом по `## Coverage`) предлагает
  3–4 аспекта для углубления; бот показывает кнопки «🔎 Углубить: <аспект>». Нажатие — новый прогон с темой
  `<компонент>: <аспект>`, `parent_run_id` в `request`, контекст родителя (`evals`-подобный снимок из `trace.json`)
  подключается как `local`-документ в `hybrid`. `/history` показывает цепочки (родитель → дети). Режим Detailed
  остаётся в интерфейсе с пометкой «экспериментальный» (решение 5).
- **Приёмка.** Цепочка из 3 углублений по io_uring суммарно ≤ 15 мин и покрывает подтемы не хуже detailed-эталона
  по золотому списку.

### MP-52 — кнопки

- «📎 Добавить документ и повторить» (ожидает файл → `hybrid` → повтор темы), «🔁 Повторить и сравнить» (MP-43),
  «🔎 Углубить» (MP-50). Переключатель «⚡ быстро / 🛡 проверенный» (выключает MP-14/MP-30/MP-41) — если время
  прогона станет мешать (решение 1).

### MP-43 — повтор для согласованности

- **Как.** Второй прогон той же темы и настроек; diff листов фактов (MP-30) по `aspect + claim`; расхождения
  (разные `value` или факт только в одном прогоне) — списком в сообщение и в `quality.consistency`.
- **Приёмка.** Расхождения выводятся; на теме с известной ловушкой (lock-free rte_ring) расхождение видно.

### MP-53 — предупреждение о невыполнимом в тексте

- `heuristics.py`: «timing diagram», «pinout», «chart», «graph», «schematic», «waveform» в теме → строка в
  конфигураторе «модель не рисует; будет таблица/формула». Не блокирует.
- **Приёмка.** Срабатывает на E4, не срабатывает на E1–E3, E6.

## 2. Приёмка волны

1. RM0090 (PDF) обрабатывается; библиотека подключается автоматически; E4 без выдуманных битов.
2. Карточка отчёта в превью; цепочки углублений в `/history`.
3. Время summary ≤ 9 минут; углубление ≤ 5 минут.
4. Тесты: разбор `library.yaml`, `hybrid` payload, карточка, цепочки, эвристика.
5. Слепая сверка по `evals/blind/README.md`: не хуже итога волны 4 по серьёзным и must_mention (база волны 1 перепроверяется в том же проходе).

## 3. Журнал

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | мозг проекта | Волна открыта. |
| 2026-10-17 | ревьюер | Волна начата: порядок и правила — раздел 0.1. Первый шаг — MP-60. |

## 4. MP-60: результаты

**Коммиты и образы.** Код: модуль `scripts/core_ext/researchlab_pdf.py` (новый), патч 4f переписан (case 2 → модуль), патч 4g (загрузчик документов отдаёт путь файла), патч 4h (установка модуля), исправление K в `researchlab_context.py` (локальный документ не режется по лимиту 4 чанка на источник). Образ ядра `localhost:5000/researchlab/gpt-researcher:0.3.33` (digest `sha256:e60da71f…`). Тег `0.3.32` (digest `sha256:cd7d7d3b…`) собран и запушен до исправления K, на поде не остался: тег не перезаписывается, поэтому сборка ушла в 0.3.33. Бот не менялся (`0.6.23`). Хэши коммитов — в журнале.

**Helm.** Ревизия 76 (`searchCache=replay`, версия 0.3.32), 77 (replay, 0.3.33), 78 (`searchCache=off`, 0.3.33). `printenv` в обоих подах: `SEARCH_CACHE` совпал с ревизией, `DOC_PATH=./my-docs`, `SIMILARITY_THRESHOLD=0.35`.

**Тесты.** Бот: 1202 passed, 7 skipped; ruff и mypy чисты. Образ ядра: `test_core_pdf.py` вместе с `test_core_context_22.py` и `test_core_subtopics_cap.py` — 59 passed (PyMuPDF есть только в образе ядра; три PDF-теста в образе бота пропускаются).

**Документ для проверки.** Синтетический `my-docs/test/RM0090_synthetic.pdf`: 60 страниц, 68 868 символов (больше бюджета 49 152), оглавление: глава 28 «Serial peripheral interface», `28.5 Control registers`, `28.5.1 SPI control register 1 (SPI_CR1)`, `28.5.2 …(SPI_CR2)`, `28.5.3 SPI status register (SPI_SR)`, остальные главы — заполнители. Файл в `.gitignore` (`my-docs/*`), в коммит не попал.

**Прогон.** Тема E4 (`STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams`), профиль hardware, Objective, `report_source=local`, `--replay alki3k6o` (для локального источника поиска нет, Tavily 0). Run `4vk55tk2`, `degraded` (`no_fact_sheet`), 52 с. Предыдущие попытки: `ypz72hl4` — failed (тема не точная и без `--replay`, в режиме replay не стартовал); `xb3xhjvh` — точная тема E4, образ 0.3.32 до исправления K, контекст 1 473 символа (4 чанка из-за лимита K), в анализ не берётся.

`local_docs` (трейс, `context_stats`): files 1, sections 60, chunks 115, selected 81, `empty_selection` 0, method `toc`, threshold 0.35, budget 49152, sub-queries 8. `per_file`: `RM0090_synthetic`, toc, 60 разделов, 115 чанков.

В контекст попали разделы главы 28: `28`, `28.5`, `28.5.1`, `28.5.2`, `28.5.3` с крошками (8 крошек из 52 относятся к главе 28; всего 52 крошки, контекст 38 899 символов). Первые три чанка (после общего заголовка `[1] Source: RM0090_synthetic`): `Section: RM0090_synthetic > 1 Chapter 1 topic 7 overview`, `Section: RM0090_synthetic > 2 Chapter 2 topic 14 overview`, `Section: RM0090_synthetic > 3 Chapter 3 topic 21 overview`.

**Наблюдения (без выводов).**
- Порог 0,35 с эмбеддингами nomic пропускает 81 из 115 чанков: синтетические заполнители проходят порог наравне с разделами регистров, решает бюджет и порядок по сходству. Для реального RM0090 это надо мерить отдельно.
- Лист фактов по локальному контексту: `all facts dropped` (raw 11, проверка цитат не нашла), прогон `degraded` (`no_fact_sheet`).
- Все чанки одного PDF идут под одним заголовком `[1] Source: RM0090_synthetic`, разделы разделены строками `Section:`; нумерация источников для локального документа остаётся одной на файл (как раньше).
- Исправление K применяется ко всем локальным документам (`my-docs`, не только PDF): ограничение «4 чанка на источник» для них снято, бюджет сохранён.

**Приёмка MP-60 на настоящем RM0090** — отдельно, когда владелец положит файл.

**Не сделано по плану.** Настоящий RM0090 (ждёт владельца). Проверка тем отдельно от E4 не делалась. `cli_research.py` не менялся: для прогона локального источника использована копия в scratchpad с переменной `REPORT_SOURCE` (в репозитории такой опции нет — см. backlog).
| 2026-10-17 | рабочий агент (В1) | **MP-60**: разделы PDF (оглавление, заголовки с номерами, Markdown), чанки ≤ 1000 с крошками, отбор по эмбеддингам с порогом и целыми чанками, пустой отбор — пустой контекст; ядро 0.3.33 (0.3.32 собран до исправления K и не развёрнут), бот без изменений; тесты 1202 / 7 (бот), 59 (ядро); replay-прогон E4 `4vk55tk2` на синтетическом PDF; helm 76–78. «MP-60: результаты» (§4). |
| 2026-10-17 | ревьюер | MP-60 ✅ офлайн по diff `a02da42..f99b3fa` (ядро 0.3.33; 0.3.32 не перезаписан — верно; revision 76–77 `replay` → 78 `off`); тесты 1202 / 7 (бот), 59 тестов ядра в его образе. Разделы по оглавлению, «крошки», отбор по эмбеддингам, пустой отбор без оглавления; лимит «4 чанка на источник» больше не режет локальные документы. На синтетическом PDF (60 стр.) в контекст попала глава 28 с регистрами. Замечания, которые идут в MP-61: (1) B5-2 — лист фактов на локальном контексте отбрасывает все факты (`no_fact_sheet`): чинить сейчас, иначе hybrid и библиотека без листа; (2) B5-3 — `--report-source` в `cli_research.py` в репозитории; (3) отобранные чанки идут в порядке документа — первыми заполнители; порядок по сходству или разделы с регистрами вперёд; (4) B5-4 — номер `[n]` на раздел документа, чтобы цитаты различали регистры. Приёмка на настоящем RM0090 — когда владелец положит файл. |

## 5. MP-61: результаты

**Коммиты и образы.** Код и замечания MP-60 — в одном коммите (хэш — в журнале). Ядро `localhost:5000/researchlab/gpt-researcher:0.3.34` (digest `sha256:693212af…`), бот `localhost:5000/researchlab/telegram-bot:0.6.24` (digest `sha256:7403a058…`). Чарт `0.6.24`. Тег ядра 0.3.33 (`e60da71f…`) и бота 0.6.23 остаются в истории. Тесты: бот 1212 passed, 7 skipped; ruff и mypy чисты; образ ядра — 59 passed на PDF- и контекстных тестах (тесты в `telegram_bot/tests/test_core_hybrid.py` и `test_core_pdf.py`).

**Helm.** Ревизии 79 (replay, 0.3.34 / 0.6.24), 80 (`searchCache=off`). Printenv: `SEARCH_CACHE` совпал. `LOCAL_DOCS_BUDGET_SHARE` в helm не выведен: действует значение по умолчанию 0,6 из кода.

**Замечания MP-60.**
1. B5-2 (факты на локальном контексте). Причина: модель писала в поле `source` имя файла (`RM0090_synthetic`), а не номер, и `int()` отбрасывал все факты как `no_source`. Исправлено: номер или имя источника (точное имя из заголовков, затем номер в скобках или в начале строки). Тест: факты по имени, по `[n]` и по номеру проходят, цитата сверяется с текстом раздела, неизвестное имя даёт `no_source`. В прогоне ниже 35 фактов, `no_source` нет.
2. B5-3 (`--report-source`). `scripts/cli_research.py --report-source web|local|hybrid` (в репозитории).
3. Порядок чанков — по убыванию сходства. Сборщик контекста раньше сортировал локальные источники по URL; теперь чанки документа сохраняют порядок (лучшие первыми). Выдержка ниже.
4. B5-4 (номер на раздел). `[n] Source: RM0090_synthetic § 28.5.2 SPI control register 2 (SPI_CR2) | Tier: primary | Type: document`.

**Выдержка (первые 3 чанка контекста, прогон `zvirxxv6`).**
```
[1] Source: RM0090_synthetic § 28.5.2 SPI control register 2 (SPI_CR2) | Tier: primary | Type: document
Section: RM0090_synthetic > 28 Serial peripheral interface > 28.5 Control registers > 28.5.2 SPI control register 2 (SPI_CR2)
[2] Source: RM0090_synthetic § 28.5.1 SPI control register 1 (SPI_CR1) | Tier: primary | Type: document
Section: RM0090_synthetic > 28 Serial peripheral interface > 28.5 Control registers > 28.5.1 SPI control register 1 (SPI_CR1)
[3] Source: RM0090_synthetic § 28.5.3 SPI status register (SPI_SR) | Tier: primary | Type: document
Section: RM0090_synthetic > 28 Serial peripheral interface > 28.5 Control registers > 28.5.3 SPI status register (SPI_SR)
```

**Проверка hybrid (replay, Tavily 0).** Синтетический PDF (`my-docs/test/`), тема E4, профиль hardware, Objective, `report_source=hybrid`, `--replay alki3k6o`. Run `zvirxxv6`, completed, 108 с, Tavily 0, degraded нет.
- Первые `[n]` — документ: `[1..30]` — документ (тип `document`, Tier primary); веб — с `[31]` (`https://…`, `Tier: community`) и дальше.
- Доля документа в контексте: 0,48 по символам (контекст 49 581 символ; документ 29 491 в бюджете, веб — остаток).
- Факты: `facts_count` 35, `facts_dropped` `{no_quote_match: 6}`, `no_fact_sheet` нет.
- Цитаты в отчёте (`## ` до References): 42 вхождения, 10 различных номеров; документ — `[1..5]` (21 вхождение), веб — `[33, 35, 36, 37, 38]` (21). Чаще всего — `[38]` (16 раз, `deepbluembedded.com`, Tier community) и `[2]`, `[1]` — документ. `grounding.ungrounded_count` 0.

**Наблюдения, без выводов.** Веб-источник `[38]` цитируется чаще любого документа (16 из 42). Доля документа по символам (0,48) ниже доли бюджета 0,6; причину не разбирал. Синтетические заполнители попадают в отбор (`§ 36 Chapter 36 …` на 6-м месте) — порог 0,35 (B5-1, открыт).

**Не сделано.** Приёмка на настоящем RM0090 — отдельно. Порог по сходству (B5-1) не менялся. Вкладку hybrid в боте проверяют тесты конфигуратора; живого сообщения в Telegram не было.
| 2026-10-17 | рабочий агент (В2) | **MP-61 + замечания MP-60**: hybrid (документы первыми с долей LOCAL_DOCS_BUDGET_SHARE 0,6, веб в остатке); B5-2 исправлен (имя или номер источника в листе фактов), B5-3 (`--report-source`, лучшие чанки первыми), B5-4 (номер на раздел); ядро 0.3.34, бот 0.6.24, чарт 0.6.24; тесты 1212 / 7 (бот), 59 (ядро); replay hybrid `zvirxxv6`, Tavily 0; helm 79–80. «MP-61: результаты» (§5). |
| 2026-10-17 | ревьюер | MP-61 + замечания MP-60 ✅ по diff `86e1294..82ced69` (ядро 0.3.34, бот 0.6.24; revision 79 `replay` → 80 `off`); тесты 1212 / 7. B5-2: модель писала в `source` имя файла — теперь принимаются номер и имя; B5-3: `--report-source`; чанки документа по сходству (первые три — SPI_CR2, SPI_CR1, SPI_SR); B5-4: `[n]` на раздел. Hybrid на синтетическом PDF (E4, replay, Tavily 0): документ [1..30], веб с [31], доля документа 0.48 (0.6 — потолок, не цель), лист 35 фактов, ungrounded 0. В отчёте половина ссылок — на веб, чаще всего community [38]: на настоящем RM0090 смотреть, вытесняет ли community документ из цитат. Следующий — MP-62. |

## 6. MP-62: результаты

**Коммит и образы.** Код: `telegram_bot/app/domain/library.py` (новый: разбор `library.yaml`, сопоставление слов темы, план прогона), `models.py` (`headers.document_files`, `headers.library`), `runner.py` (план до payload, `quality.library`, строка `library:` в шапке отчёта), `scripts/core_ext/researchlab_pdf.py` (`doc_source`: читает список файлов прогона), патчи 4e и 4i (список вместо всей папки), `.gitignore` (`my-docs/library/` вне git, `library.yaml` в git), `my-docs/library.yaml` (два шаблона). Ядро `localhost:5000/researchlab/gpt-researcher:0.3.35` (digest `sha256:ca09aa4c…`), бот `localhost:5000/researchlab/telegram-bot:0.6.25` (digest `sha256:ff59c3c6…`), чарт `0.6.25`. Хэш коммита — в журнале.

**Helm.** Ревизии 81 (replay, 0.3.35 / 0.6.25), 82 (`searchCache=off`). Printenv: `SEARCH_CACHE` совпал.

**Тесты.** Бот: 1238 passed, 7 skipped; ruff и mypy чисты. Образ ядра: `test_core_pdf.py`, `test_core_hybrid.py`, `test_core_context.py` — 61 passed.

**Правило сопоставления.** Слово темы совпадает с токеном записи, если слова равны (регистр не важен) или одно из них — префикс другого и короткое из них не меньше 5 символов. Запись совпадает, если совпало хотя бы одно её слово. Отрицательные примеры в тестах: E2, E3, E5, E6 — ни одна запись не совпадает; `STM32H7`, `ring` без `rte_`, `STM` — нет. E1 совпадает с записью DPDK (`DPDK`, `rte_ring`), E4 — с записью STM32F4 (`STM32` — префикс семейства).

**Проверка (replay, Tavily 0).** Синтетический PDF временно положен в `my-docs/library/st/RM0090.pdf` (вне git, удалён после проверки).
- E4 (`STM32 hardware SPI controller specification: …`), `report_source=web`, `--replay alki3k6o`. Run `ccu6zpm7`, completed, 106 с, Tavily 0. Пользователь выбрал web, прогон пошёл в hybrid: в контексте первые номера — документ (`[1]` — `RM0090 § 28.5.2 SPI control register 2 (SPI_CR2) | Tier: primary | Type: document`, `[2]` — § 28.5.1, `[3]` — § 28.5.3), веб — с `[35]`. `quality.library` = `{version: RM0090, files: [library/st/RM0090.pdf], missing: [], matched: [[STM32F4]]}`; в шапке отчёта строка `library: "RM0090"`.
- E3 (Raft), `report_source=web`, `--replay c2zxaw5a`. Run `crq4yzji`, completed, 96 с, Tavily 0. Библиотека не подключилась: `quality.library` пуст, документа RM0090 в контексте нет, строки `library:` в шапке нет.

**Не сделано.** Настоящий RM0090 (ждёт владельца). Строка карточки в Telegram (сообщение о результате) не менялась: строка `library:` попадает в шапку отчёта (YAML), как и остальные поля карточки. Пустой `my-docs/library/` и файлы владельца в git не добавлены; `my-docs/test/RM0090_synthetic.pdf` (синтетика В1) остаётся в папке пользователя и попадает в обычные локальные прогоны.
| 2026-10-17 | рабочий агент (В3) | **MP-62**: библиотека первоисточников (`my-docs/library.yaml`, сопоставление словами темы с префиксом семейства, web → hybrid при наличии файла, добавление к своим документам, `quality.library` и строка `library:`); ядро 0.3.35 (чтение списка файлов прогона), бот 0.6.25, чарт 0.6.25; тесты 1238 / 7 (бот), 61 (ядро); replay E4 `ccu6zpm7` (web → hybrid) и E3 `crq4yzji` (без библиотеки), Tavily 0; helm 81–82. «MP-62: результаты» (§6). |
| 2026-10-17 | ревьюер | MP-62 ✅ офлайн по diff `3edc311..d2a6743` (ядро 0.3.35, бот 0.6.25; revision 81 `replay` → 82 `off`); тесты 1238 / 7. `my-docs/library.yaml` (шаблоны RM0090 и DPDK ring), файлы вне git; сопоставление — целые слова или префикс ≥ 5 символов; E4 → hybrid сам, документ [1..34], E3 — без библиотеки. Принято: тема «STM32» без серии подключает RM0090 (B6-1) — в карточке это видно, для общих тем допустимо. Строка карточки (B6-2) — в MP-51. Синтетический PDF в `my-docs/test/` (B6-3) удалить сейчас: он попадает в обычные локальные прогоны. Приёмка на настоящих документах — когда их положит владелец. Следующий — MP-51. |

## 7. MP-51: результаты

**Коммит и образы.** Код: `telegram_bot/app/domain/card.py` (новый: разбор шапки и разделов отчёта, ярусы по доменам профиля, рендер HTML и plain text), `bot/handlers/research.py` (карточка вместо абзаца Conclusion; при отказе HTML — plain text), тесты `test_card.py` и фикстуры `telegram_bot/tests/fixtures/cards/` (шесть отчётов серии Б5). Удалён `my-docs/test/RM0090_synthetic.pdf` (B6-3). Бот `localhost:5000/researchlab/telegram-bot:0.6.26` (digest `sha256:198ec11b…`). Ядро и чарт: ядро `0.3.35` без изменений, чарт `0.6.26`. Хэш коммита — в журнале.

**Helm.** Ревизия 83 (только бот, `searchCache` не передавался: `off` сохранён). Printenv: `SEARCH_CACHE=off` в обоих подах.

**Тесты.** Бот: 1260 passed, 7 skipped; ruff и mypy (`app/domain`, `app/services`) чисты. Карточка: шесть отчётов серии Б5 (`g3hwfk5o`, `qngisr7f`, `q5uwx3df`, `v3jh2zok`, `d3noddvc`, `uerx2pah`) — длина ≤ 3500, все поля на месте; отчёт без разделов; пустой Conclusion; экранирование; plain text; строка библиотеки; судья; устаревшие; Not stated не больше пяти.

**Длины карточек** (HTML / plain text, та же сборка в поде бота 0.6.26, только чтение сохранённых отчётов):
| run | HTML | plain |
|---|---|---|
| g3hwfk5o (E1) | 1248 | 1182 |
| qngisr7f (E2) | 1121 | 1074 |
| q5uwx3df (E3) | 1131 | 1072 |
| v3jh2zok (E4) | 790 | 748 |
| d3noddvc (E5) | 1090 | 1041 |
| uerx2pah (E6) | 1086 | 1039 |

**Карточка целиком** (`g3hwfk5o`, HTML как ушла бы в чат):
```
<b>📋 Карточка отчёта</b>
📌 DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers
🎯 systems · ⏱ 2 мин 41 с

<b>Выводы</b>
1. The DPDK rte_ring is a sophisticated lockless data structure that optimizes for high-concurrency environments by providing multiple synchronization modes (SP, MP, SC, MC) and specialized sync behaviors (RTS, HTS)
2. Its architecture relies on 32-bit masked indexing to handle overflows and utilizes atomic operations (including 64-bit CAS) and memory fences (Acquire/Release) to ensure FIFO integrity and thread safety
3. By utilizing cache-line alignment, it mitigates false sharing, which is critical for maintaining performance on multi-socket systems
4. The inclusion of a &quot;start/finish&quot; API for HTS modes further enables advanced features like MT-safe peeking, making it a highly flexible primitive for data plane development

<b>Not in sources</b>: —
<b>Not stated</b>
• The exact memory footprint in bytes for the rte_ring structure (excluding the object table) is not stated
<b>Покрытие аспектов</b>: covered / partial / not: 2 / 0 / 0
<b>Источники</b> (процитированные) primary / secondary / community: 4 / 1 / 6
<b>Слабые</b>: [14]
<b>Судья</b>: —
```

**Проверка в кластере.** Отправка карточки в тестовый чат не выполнялась: в проекте нет пути для отправки карточки существующего прогона, бот шлёт только владельцу и пользователям через Telegram-сессию. Проверено только сборкой в поде (выше).

**Не сделано.** Отправка в тестовый чат (нет пути). Карточка не проверена в живом Telegram: разметка принята тестами, не Telegram.
| 2026-10-17 | рабочий агент (В4) | **MP-51**: карточка отчёта (одно сообщение вместо абзаца Conclusion: выводы, Not in sources, Not stated, покрытие, ярусы, устаревшие и слабые, судья, Library, длительность; HTML и plain text); B6-3 (синтетический PDF удалён); бот 0.6.26, чарт 0.6.26; тесты 1260 / 7; helm 83 (бот), SEARCH_CACHE off; длины карточек 790–1248 символов. «MP-51: результаты» (§7). |
| 2026-10-17 | ревьюер | MP-51 ✅ по diff `ababd27..c48d807` (бот 0.6.26, revision 83); тесты 1260 / 7, из них 22 на карточку. Карточка: выводы, Not in sources / Not stated, покрытие, ярусы процитированных, слабые и устаревшие, судья, библиотека, длительность; на 6 отчётах Б5 790–1248 символов, plain-text путь есть. Синтетический PDF удалён (B6-3). Живой Telegram не проверен — нет пути отправить карточку старого прогона (B7-1); проверится на приёмке. Следующие — MP-53 и MP-43 одним шагом. |

## 8. MP-53, MP-43: результаты

**Коммит и образы.** Код: `telegram_bot/app/domain/consistency.py` (новый: нормализация, сопоставление по аспекту и порогу 0.8, счётчики, список до 20, сообщение до 10 строк, поиск папки прогона и `compare_runs`), `domain/heuristics.py` (`check_visual_request`, строка «модель не рисует; будет таблица/формула» вне `has_warning`), `bot/handlers/config.py` (строка в конфигураторе), `domain/models.py` (`repeat_of`), `services/runner.py` (`quality.consistency` для повторного прогона), `bot/handlers/research.py` (сообщение о расхождениях после карточки), `scripts/cli_research.py` (`--repeat-of`, настройки из базы, печать расхождений), тесты `test_consistency.py` (18 тестов). Бот `localhost:5000/researchlab/telegram-bot:0.6.27` (digest `sha256:28784921…`), чарт `0.6.27`, ядро `0.3.35` без изменений.

**Helm.** Ревизия 84 (replay), 85 (`searchCache=off`). Printenv: `SEARCH_CACHE` совпал.

**Тесты.** Бот: 1278 passed, 7 skipped; ruff и mypy (`app/domain`, `app/services`) чисты.

**Проверка (replay, Tavily 0).** Два прогона E1 по записи `evoamwqq`: `ul5qe7iq` (первый) и `swnitvsf` (с `--repeat-of ul5qe7iq`), оба `completed`.
- counts: first 27, second 28, пар 17, agree 14, value_mismatch 3, only_first 10, only_second 11.
- Сообщение (первые строки):
  - 🔁 Второй прогон: совпало 14, разное значение 3, только в первом 10, только во втором 11 (пар 17, порог 0.8)
  - • только в первом: lock-free single/multi producer-consumer mechanics: «MPSC mode uses CAS on the producer side and no CAS on the consumer side.»
  - • значение: lock-free single/multi producer-consumer mechanics: «RTS mode writes head.value and head.cnt atomically using 64-bit CAS.» — 64-bit / 64-bit CAS
- Первые 10 расхождений в `quality.consistency.items` (всего сохранено 20): шесть `only_first` по CAS в SPSC/MPSC/SPMC/MPMC и по `lockless`/`Ring Manager` (аспект lock-free), три `value` (32-bit / RTS 64-bit, у значения «64-bit CAS» против «64-bit»), один `only_first` по `__rte_cache_aligned`.
- Расхождение по lock-free видно: факты про CAS-модели есть в одном прогоне и не воспроизводятся во втором. Значения вида «64-bit» / «64-bit CAS» считаются разными — это шум нормализации (см. backlog B8-1).

**Не сделано.** Кнопка повтора (MP-52). Значения с хвостом «CAS» не сворачиваются.
| 2026-10-18 | рабочий агент (В5) | **MP-53 + MP-43**: визуальная строка в конфигураторе (вне предупреждений); повтор прогона `--repeat-of` и сравнение листов фактов (`quality.consistency`, сообщение до 10 строк); бот 0.6.27, чарт 0.6.27; тесты 1278 / 7; helm 84–85; replay двух E1 `ul5qe7iq` / `swnitvsf` (Tavily 0). «MP-53, MP-43: результаты» (§8). |
| 2026-10-18 | ревьюер | MP-53 + MP-43 ✅ по diff `d4a695e..899c16c` (бот 0.6.27, revisions 84 replay → 85 off); тесты 1278 / 7, из них 18 на сравнение. MP-53: строка-подсказка вне предупреждений, на E1–E6 срабатывает только на E4. MP-43: сопоставление внутри аспекта, порог 0.8, жадно один к одному; пустые значения — согласие; ошибки сравнения не роняют прогон. На replay E1 (`ul5qe7iq` / `swnitvsf`) расхождение по CAS-моделям rte_ring видно — приёмка пункта выполнена. Шум значений «64-bit» / «64-bit CAS» — B8-1. Кнопка повтора — MP-52. Следующий — MP-50. |

## 9. MP-50: результаты (углубления вместо Detailed)

**Коммит и образы.** Код: `telegram_bot/app/domain/deepen.py` (callback-данные `dp:<run_id>:<индекс>`, запасной список аспектов из `## Coverage` (partial и not in sources), дочерний запрос «тема: аспект», снимок родителя в `outputs/deepen/<run_id>/parent_snapshot.md`, порядок цепочки для `/history`), `services/deepen.py` (короткий вызов модели, при сбое — запасной путь), `services/runner.py` (`quality.deepen`, `quality.deepen_source`, снимок родителя как документ hybrid), `bot/handlers/research.py` (кнопки под карточкой, обработчик `dp:`, `parent_run_id` в запросе, `core_error` в `quality` проваленного прогона), `bot/keyboards.py` (кнопки «🔎 Углубить», Detailed «экспериментальный»), `bot/handlers/base.py` (`/history` с цепочками), `scripts/cli_research.py` (`--deepen-of`, `--aspect`). Бот `localhost:5000/researchlab/telegram-bot:0.6.29` (digest `sha256:08f1488c…`), чарт `0.6.29`. Ядро `localhost:5000/researchlab/gpt-researcher:0.3.36` (digest `sha256:69d60c56…`; патч 29, см. B9-1).

**Тег бота.** Бот 0.6.28 собран с MP-50, после правки пути ошибки пересобран под новым тегом 0.6.29 (правило «каждая пересборка — новый тег»).

**Тесты.** Бот: 1304 passed, 7 skipped (ruff и mypy `app/domain`, `app/services` чисты). Из них 20 — `test_deepen.py` (аспекты: модель и запасной путь, callback ≤ 64 байт, снимок родителя, `parent_run_id`, цепочка `/history`, клавиатура, пометка Detailed, CLI), 6 — `test_core_error.py` (путь ошибки: классификация, websocket-сервер с сообщением `error` без ожидания тайм-аута, runner с `search_cache_miss` и `core_error`, текст патча 29).

**Предложение аспектов (прогон родителя).** Родитель `b5bsvlc6` (E1 `evoamwqq`, replay, research_report), completed, 107 с, Tavily 0. `quality.deepen` = `["cacheline alignment strategies", "starvation prevention mechanisms", "bulk and burst operations", "non-preemptible execution impacts"]`, `deepen_source` = `model`.

**Дочерний прогон и путь ошибки.**
- `i6iesr4f` (углубление по «cacheline alignment strategies», replay evoamwqq): ядро остановило задачу на промахе `search_cache_miss` (ключ `bb3fba659ed86d1e`), ответа боту не ушло, прогон висел в `running` до снятия владельцем. Это и есть B9-1. Статус в базе: `interrupted` (рестарт бота при деплое ревизии 87, «Бот перезапускался, прогон прерван»). Tavily 0.
- `aghfkjcl` (то же углубление, после исправления): completed/failed за 0 с (wall 1 с), `status = failed`, `quality.core_error = search_cache_miss`, `core_error_detail` с ключом; в логах ядра одна строка `Error running task: search cache miss …`, Tavily 0. Путь ошибки работает.

**Ревизии helm.** 86 (replay, бот 0.6.28, ядро 0.3.35), 87 (replay, бот 0.6.29, ядро 0.3.36), 88 (`searchCache=off`). Printenv `SEARCH_CACHE` совпал в обоих подах на каждой ревизии.

**Не сделано по плану.** Углубления №2 и №3 на replay не запускались (у детей новые запросы: replay на промахе не проверяет цепочку). Проверка «3 углубления ≤ 15 мин» и сравнение с detailed-эталоном — на живой приёмке волны. Снимок родителя лежит в `outputs/deepen/`, а не в папке дочернего прогона, которой ещё нет на момент запуска (отличие от задания). Дочерний прогон читает снимок через `../outputs/deepen/<run_id>/` (как документ hybrid).
| 2026-10-18 | рабочий агент (В6) | **MP-50 и B9-1**: углубления вместо Detailed (предложение аспектов моделью с запасным путём по Coverage, кнопки «🔎 Углубить» callback ≤ 64 байт, дочерний прогон с `parent_run_id` и снимком родителя как документом hybrid, цепочки в `/history`, Detailed «экспериментальный», `--deepen-of`); ошибка задачи ядра уходит боту (`type error`, патч 29), проваленный прогон с `quality.core_error`; бот 0.6.29, ядро 0.3.36, чарт 0.6.29; тесты 1304 / 7; replay: родитель `b5bsvlc6`, путь ошибки `aghfkjcl` (failed за 0 с, Tavily 0); helm 86–88. «MP-50: результаты» (§9). |
| 2026-10-18 | ревьюер | MP-50 ✅ (офлайн) + B9-1 ✅ по diff `3e935b5..5859ada` (ядро 0.3.36 патч 29, бот 0.6.29; 0.6.28 не перезаписан — верно; revisions 86–87 replay → 88 off); тесты 1304 / 7, из них 20 на углубления и 6 на путь ошибки. Аспекты на E1 предложены моделью (4 шт.), запасной путь — строки Coverage; callback `dp:<run_id>:<i>`; ребёнок — hybrid со снимком родителя, `parent_run_id` в request. Путь ошибки: промах replay закрывает прогон failed за 1 с с `quality.core_error = search_cache_miss` (aghfkjcl), бот и CLI одинаково. Цепочка ≤ 15 мин и сравнение с detailed — на живой приёмке (B9-3). i6iesr4f снят владельцем на хосте (CLI-процесс, очередь бота не держал); в поде сигнал не проходит — B9-4. Следующий — MP-52. |

## 10. MP-52: результаты (кнопки под карточкой)

**Коммит и образы.** Код: `telegram_bot/app/domain/upload_wait.py` (новый: ожидание файла на 10 минут, один на пользователя, тип PDF/MD/TXT, отмена, истечение), `bot/keyboards.py` (`get_card_keyboard`: «📎 Добавить документ и повторить» `rd:<id>`, «🔁 Повторить и сравнить» `rc:<id>`, затем «🔎 Углубить» `dp:<id>:<i>`; отмена `rx`), `bot/handlers/research.py` (обработчики `rc:`, `rd:`, `rx`, функция `start_from_upload` — тот же `cb_start_research`, те же слот и очередь), `bot/handlers/documents.py` (документ во время ожидания — файл повтора, не «Мои документы»; размер и тип проверяются), `bot/handlers/base.py` (`/cancel` снимает ожидание), `domain/models.py` (`extra_document`), `services/runner.py` (прогон с файлом: hybrid, документы пользователя и файл). Бот `localhost:5000/researchlab/telegram-bot:0.6.30` (digest `sha256:ba4aabf9…`), чарт `0.6.30`. Ядро без изменений: `0.3.36`.

**Переключатель «⚡ быстро / 🛡 проверенный»** не делаем (решение 1: только если время станет мешать). Отмечено здесь.

**Тесты.** Бот: 1328 passed, 7 skipped; ruff и mypy (`app/domain`, `app/services`) чисты. Из них 24 — `test_repeat_buttons.py`: клавиатура (состав, порядок, без дублей, callback ≤ 64 байт), ожидание файла (успех, отмена кнопкой и `/cancel`, тайм-аут 10 минут, неверный тип сохраняет ожидание, слишком большой файл), повтор с `repeat_of`, занятый слот (ответ «уже запущено», прогон не стартует), план прогона с файлом (hybrid, документы пользователя и файл).

**Проверка (replay, Tavily 0).** «Повторить и сравнить» на E1 (`evoamwqq`) через тот же путь, что кнопка, — CLI `--repeat-of ul5qe7iq --replay evoamwqq` (`ResearchRequest.repeat_of` → runner → сообщение о расхождениях). Прогон `fae7mz7d`, completed, 107 с, `repeat_of = ul5qe7iq`, Tavily 0 (в логах ядра за 10 минут 0).
- Сообщение о расхождениях: «🔁 Второй прогон: совпало 11, разное значение 0, только в первом 16, только во втором 10 (пар 11, порог 0.8)».
- Первые строки: «только в первом» по lock-free: «The Ring Manager is a fixed-size queue…», «The ring implementation is lockless.», «The ring supports bulk dequeue and bulk enqueue.», «MPSC mode uses CAS on the producer side…».

**Ревизии helm.** 89 (replay, бот 0.6.30), 90 (`searchCache=off`). Printenv `SEARCH_CACHE` совпал в обоих подах.

**Не сделано.** Живой Telegram (не нужен по условию). Кнопки в живом чате не нажимались: обработчики проверены офлайн.
| 2026-10-18 | рабочий агент (В7) | **MP-52**: кнопки под карточкой «📎 Добавить документ и повторить» (ожидание файла PDF/MD/TXT на 10 минут, отмена кнопкой и /cancel, повтор hybrid с файлом и repeat_of), «🔁 Повторить и сравнить» (repeat_of, сообщение о расхождениях), «🔎 Углубить» в одной клавиатуре; прогон из кнопки — тот же слот и очередь; переключатель быстро/проверенный не делаем; бот 0.6.30, чарт 0.6.30; тесты 1328 / 7; replay «повторить и сравнить» на E1 `fae7mz7d` (repeat_of ul5qe7iq, Tavily 0); helm 89–90. «MP-52: результаты» (§10). |
| 2026-10-18 | ревьюер | MP-52 ⚠️ по diff `5125287..a95f451` (бот 0.6.30, revisions 89 replay → 90 off); тесты 1328 / 7, из них 24 на кнопки; replay «Повторить и сравнить» fae7mz7d — сообщение о расхождениях есть, Tavily 0. **Возврат на доработку:** `cb_deepen`, `cb_repeat_compare` передают в `cb_start_research` колбэк карточки, а тот делает `callback.message.edit_text(...)` — статус прогона затирает карточку отчёта вместе с её кнопками (MP-50 тоже). Нужно: старт из кнопок карточки шлёт новое сообщение статуса, карточка остаётся; тест на это. Переключатель «быстро / проверенный» не делается (решение 1). |

**Доработка MP-52 (bbee2e6, ревью).** Старт из кнопок карточки («🔎 Углубить», «🔁 Повторить и сравнить») затирал карточку: статус шёл через `edit_text` карточки, вместе с её кнопками. Исправлено: `cb_start_research(status_new_message=True)` шлёт статус новым сообщением (`callback.message.answer`), карточка и её кнопки не меняются; занятый слот отвечает alert и карточку не трогает. Конфигуратор и путь из документа — без изменений. Тесты: `test_repeat_buttons.py` (4 новых: статус новым сообщением, конфигуратор как раньше, занятый слот, кнопки карточки передают флаг). Бот `localhost:5000/researchlab/telegram-bot:0.6.31`, чарт `0.6.31`, ядро `0.3.36` без изменений; тесты бота 1332 / 7; helm revision 91 (`searchCache=off`).
| 2026-10-18 | рабочий агент (В7, доработка) | **MP-52, исправление по ревью**: старт из кнопок карточки шлёт статус новым сообщением, карточка с её кнопками не меняется; занятый слот не трогает карточку; тесты 1332 / 7; бот 0.6.31, чарт 0.6.31; helm 91 (`searchCache=off`). |
| 2026-10-18 | ревьюер | MP-52 ✅ после доработки по diff `bbee2e6..9a588b1` (бот 0.6.31, revision 91, searchCache off); тесты 1332 / 7. Старт из кнопок карточки (углубить, повторить и сравнить) шлёт статус новым сообщением, карточка и её кнопки остаются; конфигуратор правит своё сообщение, как раньше; занятый слот — alert. Код волны 5 закончен. Живая приёмка ждёт владельца: RM0090 в `my-docs/library/st/` и Tavily pay-as-you-go (остаток ≈ 82 из 1000). |
