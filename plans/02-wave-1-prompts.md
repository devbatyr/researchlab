# Волна 1 — промпты

Бывший план «Prompt Upgrade» с поправками, принятыми 2026-10-15. Цель: убрать противоречия и шум в промптах,
дать каждому вызову LLM свои правила, ввести нумерованные источники.
Состояние: **открыта 2026-10-15; фаза 0 закрыта 2026-10-16 (рассуждение выключено), фаза 1 принята с R-1.1.**

## 0. Рамки

**Можно менять:**
- тексты в `telegram_bot/app/domain/profiles/*.yaml` и `build_universal_rules` (`profiles/__init__.py`);
- тексты промптов, которые `scripts/patch_server_utils.py` вставляет в ядро, и какие вызовы LLM получают какие
  директивы (новые патчи — в том же стиле `apply()` с якорем);
- upstream-промпты `gpt_researcher/prompts.py` — через патч;
- пост-обработку контекста в патче 7a (нумерация, MP-20) и формирование `## References` в боте (`runner.py`,
  `grounding.ensure_sources_section`);
- расчёт `total_words` в патче 7a (MP-32);
- температуру писателя — только как A/B через переигрывание (решение 6);
- тесты `test_profiles.py`, новые тесты на тексты промптов и на `References`.

**Нельзя менять:** извлечение фактов в `grounding.py`, `quality.py`, UI бота, модели и `num_ctx`, ретривер,
скрапер, бюджет контекста (`PROMPT_CONTEXT_SHARE`, `CHARS_PER_TOKEN`), фильтр C1, pinned-подзапросы, число
подзапросов, порог сходства.

**Ограничения совместимости (обязательны):**
1. Отчёты `research_report` и `detailed_report` заканчиваются разделом `## Conclusion` (или `Summary`) — на нём
   держится детектор обрыва.
2. Раздел источников ровно один: `## References`, который после MP-20 строит бот. Валидатор понимает `[n]` и `[n:m]`.
3. Каноническая фраза отсутствия данных одна: **`Not stated in the collected sources`** (дословно).
4. Всё на английском: промпты, подзапросы, отчёт.
5. Каждая сборка образа — новый тег; теги — в `helm/researchlab/values.yaml`.

## 1. Как собирается промпт сейчас

| Вызов LLM | Модель | system | user | Директивы профиля / grounding |
|---|---|---|---|---|
| Подзапросы (`generate_sub_queries`) | STRATEGIC | `role_prompt` + `Search Strategy & Directives` (патчи 4, 5c) | upstream `generate_search_queries_prompt` («objective opinion») | только поисковые |
| Список подтем (detailed) | SMART | — | upstream `generate_subtopics_prompt` + анти-топология (патч 8) | нет |
| Черновые заголовки (detailed) | SMART | `role` | upstream `generate_draft_titles_prompt` | нет |
| Отчёт / подотчёт / план (`generate_report`) | SMART | `role_prompt` | upstream-промпт по типу + `CRITICAL ENGINEERING & REPORTING DIRECTIVES` (требования профиля → тон → 7 общих правил) + `_closed_domain` (патч 7a) | **да** |
| Введение (detailed) | SMART | `role_prompt` | upstream `generate_report_introduction` | **нет** |
| Заключение (detailed) | SMART | `role_prompt` | upstream `generate_report_conclusion` («implications or next steps») | **нет** |

Размер `report_instructions`: 2,8–4,9 тыс. символов в зависимости от профиля и тона. Контекст подаётся как
`Information: "{context}"`, без разделителей и номеров.

## 2. Проблемы

### Противоречия — главная причина выдумок у 12B без рассуждения

| ID | Проблема | Где |
|---|---|---|
| PR-01 | «Пиши `Not stated…`» и тут же «Follow up immediately with first-principles decomposition». В systems ещё и список `ulimit`, `sysctl`, `tcp_rmem` — готовый шаблон для заполнения из памяти. Конфликтует с `_closed_domain` п.5 | `profiles/__init__.py` правило 4, `systems.yaml` (`Decomposition at OS & runtime level…`) |
| PR-02 | Upstream: «You MUST determine your own concrete and valid opinion». Тон Objective: «Exclude all evaluative judgments» | upstream `generate_report_prompt`, `report_directive_en` Objective |
| PR-03 | «NO FALSE BALANCE… uncompromising conclusion» против «Do NOT make conclusions beyond what sources state» | правило 3, `_closed_domain` п.5 |
| PR-04 | «at least {total_words} words… as long as you can» против «zero fluff» и `Not stated`. При нехватке фактов модель добирает объём водой или выдумкой | upstream, правило 6 |
| PR-05 | В hardware своя фраза: `Data is not provided in verified sources` | `hardware.yaml` |
| PR-06 | Hardware: «Dissect **typical** hardware failure modes» против «risks ONLY if documented» | `hardware.yaml` |
| PR-07 | APA требует автора и дату (отсюда выдуманные «(2026)»); «every url hyperlinked» против «reference list… without hyperlinks» | upstream `generate_report_prompt` |

### Профильные примеры работают как безусловные директивы

| ID | Проблема | Где |
|---|---|---|
| PR-08 | `systems` всегда тянет поиск к io_uring, epoll, jemalloc, а тон Objective — к «Linux kernel documentation, man pages», какой бы ни была тема. По ревью G4–G7 директивы про память и рантайм уводили отчёты в Kafka, Disruptor, аллокаторы | `systems.yaml` `base_subquery_guidance`, `tones.Objective.search_directive` |
| PR-09 | Обязательные блоки, неприменимые к теме: «Mandatory comparative matrix» при одном компоненте, «SPECIFICATION PARITY» во всех профилях, «catalog of syscalls» в Objective, «timing diagrams, pinouts» в hardware (текстовая модель их не нарисует) | `systems.yaml`, `general.yaml`, правило 5, `hardware.yaml` |

### Перегрузка и шум

| ID | Проблема | Где |
|---|---|---|
| PR-10 | Запрет на топологию повторён 5 раз; пример `"Node A -> Protocol -> Node B"` внутри запрета работает как затравка | все профили, `__init__.py`, патч 8 |
| PR-11 | Caps-lock повсюду (CATEGORICALLY, STRICTLY, MANDATORY, CRITICAL): приоритеты стираются. «Translate quotes» повторён 3 раза | везде |
| PR-12 | Шум: «as of 2026» в каждом `role_prompt`, «exhaustive, mathematically rigorous», upstream «this is very important to my career», «handoff to a downstream Architecture Agent» | `*.yaml`, upstream, патч 8 |

### Покрытие стадий

| ID | Проблема | Где |
|---|---|---|
| PR-13 | Введение и заключение в detailed идут без grounding-правил. Заключение просит «implications or next steps» | upstream, патчи 7b/7c |
| PR-14 | Подотчёты detailed получают все директивы целиком (матрица в каждом из 5 подразделов). Режим «План» получает директивы отчёта | патч 7a |
| PR-15 | Подзапросы: просим 3–4 запроса и даём ~15 тем. Нет формата (длина, без кавычек и операторов), нет примера. Upstream «form an objective opinion» поиску ничего не даёт | `base_subquery_guidance`, `search_directive`, upstream |

### Структура user-сообщения

| ID | Проблема | Где |
|---|---|---|
| PR-16 | Контекст в кавычках `Information: "{context}"`, внутри свои кавычки и markdown. Граница «данные / инструкции» размыта, нумерации нет | upstream, патч 7a |
| PR-17 | Нет скелета отчёта, финального чек-листа, примера строки «факт + ссылка» и строки `Not stated…`. С `think=false` короткий чек-лист в конце сообщения действует сильнее, чем 7 правил в середине | патч 7a |

## 3. Фазы

Порядок фаз обязателен. Каждая фаза — отдельные коммиты и запись в журнале. Следующая фаза — после приёмки.

**Приёмка каждой фазы (общая часть):** дампы (MP-04) новой версии; переигрывание (MP-01) на контекстах E1–E6 —
таблица «база → фаза» по золотому счёту (MP-02); 3 живых прогона (E1, E3, E4) — без регрессий по карточке прогона;
тесты зелёные. Ревьюер читает дампы и отчёты переигрывания.

### Фаза 0 — A/B рассуждения (решение 8, D-20)

Выполняется до любых правок промптов: от решения зависит, под какой режим модели их писать.

- **PU-0.1** `replay_writer.py`: флаг `--stream` (как в живом прогоне: `stream=true`, ответ собирается из чанков,
  `thinking` — тоже). Вариант `prod` приёмки фазы гоняется со стримингом.
- **PU-0.2** Матрица: контексты E1 `okiaxwca`, E2 `xyjv5v55`, E3 `22zskrif`, E4 `kgftsm7s`, E6 `r6cxz6oc` ×
  варианты `prod` (think не передаётся) и `nothink` (`think=false`) × K=3. Около 50 мин GPU; только когда нет
  живых прогонов.
- **PU-0.3** Таблица по вариантам: доля пустых `content`, длина, `eval_count`, `thinking`, время, `must_mention` %,
  нарушения `must_not_claim`, `off_topic`, пометки валидатора — среднее и разброс по K.
- **PU-0.4** Ручная сверка смысла ревьюером: k1 и k2 обоих вариантов на всех 5 контекстах (20 отчётов).

**Правило решения (зафиксировано до результатов):** `nothink` выигрывает, если (1) пустых `content` не больше, чем
у `prod`; (2) среднее `must_mention` не ниже `prod` более чем на 5 п.п.; (3) нарушений `must_not_claim` не больше;
(4) смысловых ошибок по ручной сверке не больше (сумма по 10 парам). Иначе остаётся рассуждение.

**Следствие (фаза 0b, отдельные коммиты):** в любом случае чинится патч 2b — `think` реально уходит в Ollama из
`OLLAMA_THINK` (провайдер узнаётся надёжно, не через `self.provider`), а при пустом `content` — один повтор с
`think=false` и запись в `llm_calls` (`retry_reason`). Значение `OLLAMA_THINK` в `values.yaml` — по итогу A/B.
Сборка ядра с новым тегом, деплой, 1 смоук-прогон; запись в `docs/DECISIONS.md`.

### Фаза 1 — противоречия (PR-01…PR-07)

- **PU-1.1** Правило 4: «Если в источниках нет значения — `Not stated in the collected sources`. Механизм объяснять
  можно, но **любое** число, лимит, имя регистра, флага или функции — только из источников, со ссылкой».
  Блок `Decomposition at OS & runtime level…` в systems удалить.
- **PU-1.2** Одна каноническая фраза во всех профилях (PR-05). Тест: в собранных инструкциях нет других вариантов.
- **PU-1.3** Hardware: «failure modes documented in the sources» вместо «typical» (PR-06).
- **PU-1.4** Выводы: одна формулировка вместо правила 3 и `_closed_domain` п.5. «Делай прямой вывод, когда источники
  его поддерживают; иначе — что неизвестно». Для Objective — без оценок (PR-02, PR-03).
- **PU-1.5** Upstream `generate_report_prompt` переопределить патчем: убрать «own opinion» (для Objective); убрать
  «career»; вместо «at least N words / as long as you can» — «Target ≈ N words. Stop when the sources are exhausted;
  never pad», где N — из **MP-32**; цитирование — `[n]` (MP-20); APA и выдуманные авторы/даты запрещены (PR-04, PR-07).
- **MP-32 Динамическая длина.** В патче 7a: `total_words = clamp(context_chars / 15, 700, 2500)`; при
  `report_source=local` — по размеру документа. Приёмка: на тонком контексте (≤ 10k символов) отчёт короче и без
  воды; на полном — прежней длины.
- **A/B температуры писателя** (решение 6): текущая 0.35 (не 0.25, см. MP-04) против 0.25 и 0.15 через переигрывание на E1–E6 × 2 повтора.
  Победитель — в `values.yaml` (`TEMPERATURE`, MP-72) только если по золотому счёту не хуже и ложных пометок не больше.

**Приёмка:** в дампах нет ни одной пары взаимоисключающих инструкций (ревьюер проверяет по PR-01…07); общая часть.

### Фаза 2 — сжатие и отвязка профилей (PR-08…PR-12)

- **PU-2.1** `build_universal_rules` ≤ 1200 символов: 5–6 пронумерованных правил, без caps-lock, запрет на топологию
  **один раз**, без примера-затравки. Повторы в `role_prompt`, `report_requirements_en`, `base_subquery_guidance`
  и патче 8 убрать.
- **PU-2.2** `role_prompt`: 2–3 предложения (кто ты, что делаешь, чего не делаешь). Без «as of 2026» и «exhaustive».
- **PU-2.3** Профильные примеры (io_uring, syscalls, jemalloc, timing diagrams) из поисковых директив **убрать
  совсем** (поправка PU+4): оставить только классы источников («official documentation, specifications, source code,
  reference manuals, errata»). В директивах отчёта примеры допустимы только как «e.g., when relevant to the topic».
- **PU-2.4** «Mandatory comparative matrix» → «comparison table when the topic compares two or more components;
  for a single component — a parameter table with values from the sources only». SPECIFICATION PARITY — только в
  systems и hardware.
- **PU-2.5** Бюджет: `report_instructions` ≤ 2500 символов для любой комбинации профиль × тон. Проверяется тестом.

**Приёмка:** бюджеты выполнены (тест); в дампе темы E3 (Raft) и E6 (PostgreSQL WAL) в поисковых директивах нет
io_uring/epoll/jemalloc; ревьюер не находит повторов и противоречий; общая часть.

### Фаза 3 — покрытие стадий (PR-13…PR-15)

- **PU-3.1** Введение и заключение: короткий блок grounding (факты только из текста отчёта и контекста, ссылки `[n]`
  сохраняются, без новых чисел). Заключение: «main findings, limitations and open questions (what the sources do not
  answer)» вместо «implications or next steps». Заголовок `## Conclusion` обязателен.
- **PU-3.2** Директивы по типу отчёта: `subtopic_report` — grounding и цитирование без требования таблицы в каждом
  подразделе; `outline_report` — только grounding и анти-топология; `research_report` — полный набор.
- **PU-3.3** Подзапросы: формат «3–8 words, plain keywords, no quotes or operators, one aspect per query», один
  пример, поисковые директивы профиля ≤ 400 символов, upstream «objective opinion» убрать. Число запросов не менять.

**Приёмка:** дампы всех вызовов содержат нужные правила; в дампе заключения нет «next steps»; общая часть.

### Фаза 4 — структура сообщения отчёта (PR-16, PR-17) и нумерация источников

- **MP-20 Нумерованные источники и детерминированный `## References`** (обязательно, поправка PU+2).
  - Патч 7a: пост-обработка строки контекста — сгруппировать чанки по URL (`Source:` в заголовке чанка), присвоить
    номера `[1..n]` в порядке первого появления, переписать заголовок чанка как `[n] Source: <url>` (поля `Tier:` и
    `Version:` добавит волна 2). Карта `n → URL` — в `trace.json` (`content.source_map`) через `websocket.send_json`
    по образцу патча 10.
  - Промпт: «Cite as `[n]` right after the fact; several sources — `[2][5]`. Do **not** write a reference list;
    it is generated automatically».
  - Бот (`runner.py` + `grounding.py`): удалить любой раздел источников, написанный моделью; добавить `## References`
    из карты — сначала процитированные `[n]` с URL в порядке номеров, затем `### Other collected sources`.
    Инвариант «ровно один раздел источников» сохраняется; `ensure_sources_section` переписывается под карту;
    старое поведение (без карты) — запасной путь для старых трейсов.
  - Тесты: карта из трейса, рендер `References`, удаление модельного списка, `[n]`/`[2][5]` распознаются.
  - Приёмка: в отчёте нет авторов/годов, придуманных моделью; `References` совпадает с картой; валидатор по-прежнему
    видит `[n]`.
- **PU-4.1** Контекст в разделителях `<sources>…</sources>`, инструкции вне них; чанки с заголовками `[n] Source:`.
- **PU-4.2** Скелет отчёта (заголовки по умолчанию: краткий вывод → разделы по теме → таблица параметров → пробелы
  в источниках → `## Conclusion`). Заголовки рекомендательные; `## References` модель не пишет.
- **PU-4.3** Финальный чек-лист в конце user-сообщения (≤ 6 пунктов): каждое число и идентификатор со ссылкой `[n]`
  или `Not stated…`; нет разделов про интеграцию компонентов; английский; есть `## Conclusion`; список литературы
  не писать.
- **PU-4.4** Один короткий пример (2 строки таблицы: значение с `[n]` и `Not stated in the collected sources`).

**Приёмка:** дампы; общая часть; в живых прогонах — один `## References`, построенный ботом; обрывов нет.

### Фаза 5 — итоговые прогоны и приёмка волны

- **PU-5.1** Сборка образов с новыми тегами, деплой, прогоны E1–E6 по 2 раза.
- **PU-5.2** Таблица «база → после» по карточке прогона (мастер-план, раздел 6) + ручная сверка ревьюера по
  золотым спискам.

**Критерии приёмки волны:**
1. Смысловых ошибок по ручной сверке на E1–E6 **меньше**, чем в базе; новых типов ошибок нет.
2. Непомеченных выдуманных идентификаторов, hex и функций — 0. Помеченных валидатором — не больше, чем в базе.
3. Чисел и лимитов без `[n]` — меньше, чем в базе.
4. Нет разделов не по теме (Kafka и Disruptor в rte_ring, SPDK в io_uring, Raft vs Kafka ISR).
5. В `References` нет авторов и годов, придуманных моделью; список совпадает с картой `n → URL`.
6. Без регрессий: подзапросы 100 % ASCII, один раздел источников, `## Conclusion` на месте, обрывов нет, длина
   ≥ `MIN_REPORT_CHARS`, длительность ≤ 1,2× базы.

## 4. Журнал

| Дата | Фаза | Кто | Запись |
|---|---|---|---|
| 2026-10-13 | — | ревьюер | План «Prompt Upgrade» открыт. |
| 2026-10-15 | — | мозг проекта | План перенесён в волну 1 с поправками: приёмка фаз через переигрывание и золотой счёт, MP-20 обязателен, MP-32, примеры из поисковых директив убираются совсем, тема E6, A/B температуры писателя. Работы не начаты. |
| 2026-10-15 | — | ревьюер | Волна открыта после слияния волны 0. Добавлена фаза 0 (A/B рассуждения, решение 8) с правилом решения; температура писателя в A/B исправлена на 0.35. |
| 2026-10-15 | 0 | рабочий агент | **PU-0.1** `2995f56`: `replay_writer.py --stream` (`stream=true` + `"tools": []`, content и thinking собираются из чанков раздельно, счётчики — из финального чанка `done=true`; без флага поведение прежнее; ожидание свободного GPU теперь и перед каждым вызовом Ollama). Тесты (25 в `test_replay_writer.py`): сборка из чанков (обычный, только thinking, без финального чанка, пустой), счётчики, тело запроса. Живая проверка на Ollama: `think` не задан — 97 символов `thinking`, 35 токенов на «OK.»; `think=false` — 0 и 3. **PU-0.2** `cddf92d`: `evals/variants/wave1-ph0-think.yaml`; матрица 5 контекстов × `prod`/`nothink` × K=3 с `--stream`, метка `wave1-ph0-think`, 30 вызовов, **общее время 43.1 мин**, ожиданий свободного GPU в логе нет (живых прогонов не было). **PU-0.3** — подраздел «Фаза 0: результаты» ниже. Выводов «кто лучше» здесь нет: решение принимает ревьюер после ручной сверки (PU-0.4). |
| 2026-10-16 | 0 | ревьюер | PU-0.1–0.3 ✅: код `--stream` проверен, тесты 227 passed / 4 skipped, ruff и mypy чистые; заголовки вставленного `SUMMARY.md` понижены, чтобы не ломать оглавление. PU-0.4 ✅ — ручная сверка 20 отчётов (ниже). Решение 8: **`nothink`**, переход к фазе 0b. |
| 2026-10-16 | 0b | рабочий агент | **PU-0b.1–0b.3** — подробности в подразделе «Фаза 0b: результаты» ниже. Патч 2b: Ollama по `isinstance(self.llm, ChatOllama)` (с распаковкой `.bound`), `think` из `OLLAMA_THINK` в `ainvoke` и `astream`, один повтор с `think=false` при пустом `content` в обеих ветках, в `llm_calls` поля `think` и `retry_reason`; бот считает `llm_retries`. Ядро `0.3.8`, бот `0.6.10`, chart `0.6.10`, revision 33. Смоук `7szke7zm`. |
| 2026-10-16 | 0b | ревьюер | PU-0b.1–0b.3 ✅: diff патча 2b и тестов проверен (детекция по классу с распаковкой `.bound`, повтор в обеих ветках, `retry_reason` через contextvar); тесты 245 passed / 4 skipped, ruff и mypy чистые; в кластере ядро 0.3.8, бот 0.6.10, revision 33, поды Ready; в `trace.json` смоука `7szke7zm` у обоих вызовов gemma4 `think=false`. Фаза 0 закрыта. Контроль для фаз 1–4 — `nothink` из матрицы фазы 0 (тот же режим, что развёрнутое ядро 0.3.8). |
| 2026-10-16 | 1 | рабочий агент | **PU-1.1–1.5, MP-32** — тексты, патчи 12a–12e и 7a, тесты, дампы `wave1-ph1`, переигрывание `wave1-ph1` (15 вызовов) и `wave1-ph1-thin` (2 вызова); подробности в подразделе «Фаза 1: результаты» ниже. Ядро `0.3.9` собрано и запушено, **не развёрнуто** (в кластере `0.3.8`, `values.yaml` не менялся). Бот не пересобирался (тексты профилей попадут в образ при деплое фазы). Выводов «лучше/хуже» нет — приёмку делает ревьюер. |
| 2026-10-16 | 1 | ревьюер | PU-1.1–1.5, MP-32 ✅ с замечанием **R-1.1** (вырождение в цикл, см. «Ручная сверка фазы 1»): diff текстов и патчей 12a–12e проверен, тесты 327 passed / 4 skipped, ruff и mypy чистые, кластер не тронут (0.3.8 / 0.6.10). Смысловых ошибок 38 против 49 на 10 пар. |
| 2026-10-16 | 1 | рабочий агент | **R-1.1 и A/B температуры** (прямо в master): детектор вырождения (патч 13a) и защита в патче 2b, копия в `replay_writer`, ядро `0.3.10` собрано и запушено, **не развёрнуто** (в кластере `0.3.8`). Частота на E4: 0/6 и 0/6. A/B t035/t025/t015: 45 вызовов. **Найден пробел детектора:** 3 зацикливания у t025 (повтор пары длинных строк, единица > 20 символов) он не ловит — подробности в «R-1.1 и A/B температуры: результаты». Выводов по температуре нет. |
| 2026-10-16 | 1 | ревьюер | R-1.1а–в ✅ с замечанием **R-1.2** (детектор не видит цикл длинных строк — моё правило «единица 1–20 символов» было слишком узким; агент честно нашёл и не стал менять границы): diff патчей 13a и 2b и `replay_writer` проверен (обрыв стрима с `aclose`, один повтор `think=false`, копия детектора сверяется тестом); тесты 385 passed / 4 skipped, ruff и mypy чистые; кластер не тронут (0.3.8). **A/B температуры закрыт: остаётся 0.35** (решение 6) — см. «Ручная сверка температуры (ревьюер)». |
| 2026-10-16 | 2 | рабочий агент | **R-1.2 и фаза 2 (PU-2.1–2.5)** прямо в master: второе правило детектора (блок 1–4 строк × 6), потолок 35 000; тексты фазы 2; ядро `0.3.11` собрано и запушено, **не развёрнуто** (в кластере `0.3.8`), бот не пересобирался; дампы `wave1-ph2`, переигрывание `wave1-ph2` (15 вызовов). Подробности — «R-1.2 и фаза 2: результаты». Выводов нет — приёмку делает ревьюер. |
| 2026-10-16 | 2 | ревьюер | R-1.2 ✅, PU-2.1–2.5 ✅ с замечанием **R-2.1** (покрытие параметров на E6, см. «Ручная сверка фазы 2»): diff детектора и текстов проверен, тесты 572 passed / 4 skipped, ruff и mypy чистые, кластер не тронут (0.3.8). Смысловых ошибок 29 против 38 на 10 пар, выдуманных ячеек таблиц 6 против 60. |
| 2026-10-16 | 3 | рабочий агент | **Фаза 3 (PU-3.1–3.3) и R-2.1** прямо в master: grounding во введении и заключении, заключение без «implications / next steps», директивы по типу отчёта (патч 14a), формат подзапросов, `report_requirements_en` systems с настройками и умолчаниями; ядро `0.3.12` собрано и запушено, **не развёрнуто** (в кластере `0.3.8`), бот не пересобирался; дампы `wave1-ph3`, переигрывание `wave1-ph3` (15 вызовов) и подзапросов `wave1-ph3-subq` (30 вызовов). Подробности — «Фаза 3 и R-2.1: результаты». Выводов нет — приёмку делает ревьюер. |
| 2026-10-16 | 3 | ревьюер | PU-3.1–3.3 ✅, R-2.1 ✅ (см. «Ручная сверка фазы 3»): diff патчей 14a–14g, R-2.1 и `--kind subqueries` проверен, тесты 610 passed / 4 skipped, ruff и mypy чистые, кластер не тронут (0.3.8). Ошибок 38(8) против 38(9) на 10 пар — писатель `research_report` не изменился, как и ожидалось; `must_mention` E6 38,9 → 52,8 %. |
| 2026-10-16 | 4 | рабочий агент | **Фаза 4 (MP-20, PU-4.1–4.4)** прямо в master: нумерация источников в ядре (патчи 7a/7b, 15a–15c), `content.source_map` в `trace.json`, `## References` из карты в боте, `<sources>`, скелет, чек-лист и пример (патчи 12a, 15d–15j); ядро `0.3.13` и бот `0.6.11` собраны и запушены, **не развёрнуты** (в кластере `0.3.8` / `0.6.10`); дампы `wave1-ph4`, переигрывание `wave1-ph4` (15 вызовов). Подробности — «Фаза 4 и MP-20: результаты». Выводов нет — приёмку делает ревьюер. |
| 2026-10-16 | 4 | ревьюер | MP-20 ✅, PU-4.1–4.4 ✅ (см. «Ручная сверка фазы 4»): diff ядра (15a–15j, 7a/7b), бота (`grounding.py`, `runner.py`) и `replay_writer` проверен; тесты 688 passed / 4 skipped, ruff и mypy чистые; кластер не тронут (0.3.8 / 0.6.10). Ошибок 36(7) против 37(11) при отчёте на 27 % короче; ссылки `[n]` подтверждаются источником в 75 из 100 проверенных, не подтверждаются в 7. Фазы 0–4 закрыты; следующая — фаза 5 (деплой по решению владельца). |

### Фаза 4 и MP-20: результаты

#### MP-20: как устроена карта

- **Ядро → трейс.** Патч 15a добавляет в `report_generation.py` чистые функции: `_researchlab_registry(websocket)` (словарь `url → n` на весь прогон: живёт атрибутом на `CustomLogsHandler` прогона — это `websocket`, который получают и основной исследователь, и подтемы, — а без обработчика, как в `prompt_render`, в контекстной переменной), `_researchlab_number_sources(context, registry)`, `_researchlab_source_map(registry)`, `_researchlab_checklist(report_type)`. Патч 7a после обрезки контекста бюджетом (бюджет не менялся) группирует чанки по URL (чанк — `Source: <url>` + `Title:`/`Content:`/`Section:`), присваивает номера `[1..n]` по первому появлению **в прогоне** и переписывает заголовок в `[n] Source: <url>`; чанки одного URL сливаются под одним заголовком. Контекст без таких заголовков не меняется. Список вместо строки склеивается (раньше в промпт попадал `repr` списка). Патч 7b делает то же для введения; патч 15b подставляет пронумерованный контекст в `generate_report_introduction`. После каждого вызова ядро шлёт `websocket.send_json({"source_map": {"1": url, …}})` с **накопленной** картой; патч 15c (ветка в `CustomLogsHandler.send_json`, по образцу 11m) кладёт её в `trace.json` → `content.source_map` и не пересылает клиенту. В `content.context` по-прежнему уходит контекст **без** нумерации (валидатор и `export_context` видят прежний формат; `replay` на старых контекстах не ломается).
- **Сквозная нумерация в detailed.** Введение, подотчёты и заключение используют один реестр на прогон: `DetailedReport` создаёт подисследователей с тем же `websocket`, а заключение получает текст отчёта (номера в нём уже стоят). Ядро собирает контекст подтем раздельно (`subtopic_assistant.context = list(set(global_context))` + свои источники), поэтому номера не пересчитываются на подтему: один URL → один номер во всём отчёте. Проверено тестом `test_mp20_same_url_gets_one_number_across_calls_of_a_run_detailed_flow` (введение → подотчёт 1 со списочным контекстом → подотчёт 2: `a`=1, `b`=2, `c`=3, `d`=4 везде) и дампом detailed (`wave1-ph4`): `[1] Source: https://example.org/stub` стоит и во введении, и в подотчёте.
- **Проверка в образе `0.3.13`:** `CustomLogsHandler` (патч 15c) принимает `{"source_map": …}` и записывает в `content.source_map` последнюю, накопленную карту (3 записи → 3 строки), клиенту через websocket ничего не пересылается; реестр на обработчике один и тот же при повторных обращениях.
- **Бот** (`grounding.py`, `runner.py`): `remove_sources_sections` удаляет **любой** раздел источников (References, Sources, Sources (collected automatically), Bibliography, Reference List, Source Documents, Источники, Ссылки, Список литературы…; заголовок любого уровня или жирная строка; до конца документа или до следующего заголовка того же или более высокого уровня; ограждения ``` не затрагиваются; `---` перед разделом уходит вместе с ним); `extract_citations` распознаёт `[n]`, `[2][5]`, `[2, 5]` (но не `a[1]`, `[1](url)`, код); `analyze_citations`; `build_references` / `append_references` — `## References` из процитированных `[n]` по номерам, затем `### Other collected sources`; `ensure_sources_section(report, sources, source_map=None)` — с картой строит `References`, без неё — старое поведение. В `runner.py`: карта читается из `trace.json`; модельный раздел источников удаляется **до** проверки обрыва и валидатора (URL в нём больше не проверяются как факты), `References` добавляются последними; `quality.citations = {cited, invalid, model_refs_removed}`; `sources_count` в frontmatter = размер карты. Инвариант «ровно один раздел источников» проверяется тестами.
- **Старые трейсы** (без `source_map`): `runner.py` идёт прежним путём (`ensure_sources_section` без карты), `quality.citations` не пишется — тест `test_runner_without_a_map_keeps_the_old_sources_behavior`.
- **Тесты:** `test_mp20.py` (распознавание, удаление для всех заголовков/уровней, границы раздела, ограждения, `References`, идемпотентность, запасной путь, `parse_source_map`, три сценария `runner`: модельный список → карта, невалидные номера, нет карты), `test_prompt_texts.py` (нумерация: порядок, слияние чанков, списки, локальные документы, сквозной реестр, реестр на обработчике; проводка в 7a/7b/15a–15c; тексты 12a и 15d–15j), `test_replay_writer.py`, `test_prompt_render.py`. Валидатор факты с `[n]` и без находит одинаково (тест).

#### PU-4.1…PU-4.4: тексты (`research_report`; применимое к остальным — ниже)

- **PU-4.1.** `Information: "{context}" ---` → `<sources>\n{context}\n</sources>`, инструкции вне блока; «Using the above information» → «Using only the sources above». То же для подотчёта (`Context: "{context}"` → `<sources>`), введения и плана (`"""{context}"""` → `<sources>`). Чанки с заголовками `[n] Source:`.
- **PU-4.2 (скелет, дословно):** `Suggested structure (the headings are a default; adapt them to the topic): "## Summary" with the key findings; sections by topic; a parameter table where the sources give values; "## Gaps in the sources" for what they do not state; "## Conclusion".` Раздел `## References` модель не пишет: «Do not write a reference list or a "References" section; it is generated automatically.»
- **Цитирование (дословно):** `Cite as [n] right after the fact, where n is the number in the source header; for several sources write [2][5]. Do not write a reference list or a "References" section; it is generated automatically. Do NOT invent authors, publication dates, years, titles or URLs.`
- **PU-4.3 + PU-4.4 (хвост user-сообщения, дословно; добавляется последним, после директив профиля, только для `research_report`):**
```
Before you finish, check:
1. Every number and identifier carries a [n] reference or "Not stated in the collected sources".
2. There is no section about integrating components or designing a system.
3. The text is in English and ends with "## Conclusion"; there is no reference list.
Example of the table format (illustration only):
| Parameter | Value |
|---|---|
| Heat exchanger area | 12 m² [3] |
| Maximum flow rate | Not stated in the collected sources |
```
Три пункта (≤ 6); пример нейтральный (не из тем профилей). **Длина нового хвоста — 459 символов** (чек-лист + пример); `user` research-вызова в целом +517 символов (скелет, `<sources>`, хвост).
- **Для остальных типов (PU-3.2):** `subtopic_report` — `<sources>`, «Cite sources as [n] right after the fact … This is a sample text. [3]», «Cite as [n] …; Do not write a reference list; it is generated automatically», без скелета, чек-листа и примера; `outline_report` — `<sources>`, «End the outline with a "## Conclusion" section. Where useful, cite sources as [n]; do not write a reference list»; введение — «Use only facts from the sources above and add no new numbers», «Cite as [n] right after the fact … Do not write a reference list», удалена строка про гиперссылки; заключение — «Keep the [n] references of the report; do not write a reference list», пункт 3 — «keep its [n] references».
- **Правило 4 общих правил** (бот): «…must come from the sources **with a [n] reference**» (было «with a link»).
- **Бюджеты.** `report_instructions` ≤ 2500 — максимум 2092 (тест `test_prompt_budgets.py`, 20 сочетаний), прирост +9 символов от правила 4; универсальные правила по-прежнему ≤ 1200.

#### Дампы `wave1-ph4` (`--baseline`, дата 2026-10-15, ядро 0.3.13): где что стоит

Вызовы одного detailed-дампа (`systems / Analytical`), `report` и `outline` — из соответствующих типов:

| блок | subqueries | report | outline | subtopic_report | introduction | conclusion |
|---|---|---|---|---|---|---|
| `<sources>…</sources>` вокруг контекста | - | да | да | да | да | - |
| заголовок чанка `[n] Source:` | - | да | да | да | да | - |
| правило цитирования «Cite as [n]» / «Cite sources as [n]» | - | да | да | да | да | да |
| запрет списка литературы | - | да | да | да | да | да |
| скелет «Suggested structure» | - | да | - | - | - | - |
| финальный чек-лист «Before you finish» | - | да | - | - | - | - |
| пример таблицы (2 строки) | - | да | - | - | - | - |
| `## Conclusion` в задании | - | да | да | - | - | да |

Размеры (фаза 3 → фаза 4, символы; контекст-заглушка):

| вызов (systems / Analytical) | system | user |
|---|---|---|
| subqueries | 719 → 719 | 1554 → 1554 (+0) |
| report | 310 → 310 | 4250 → 4767 (+517) |
| outline | 310 → 310 | 1214 → 1303 (+89) |
| subtopic_report | 310 → 310 | 4421 → 4431 (+10) |
| introduction | 310 → 310 | 968 → 934 (-34) |
| conclusion | 310 → 310 | 980 → 933 (-47) |

По комбинациям (`report_instructions`; `user` вызова `report`/`subtopic_report` с заглушкой):

| комбинация | report_instructions | report user (заглушка) |
|---|---|---|
| systems / analytical / research_report | 2072 → 2081 | 4250 → 4767 (+517) |
| systems / analytical / detailed_report | 2072 → 2081 | 4421 → 4431 (+10) |
| systems / analytical / outline_report | 2072 → 2081 | 1214 → 1303 (+89) |
| hardware / objective / research_report | 1675 → 1684 | 3788 → 4305 (+517) |
| hardware / objective / detailed_report | 1675 → 1684 | 4433 → 4443 (+10) |
| hardware / objective / outline_report | 1675 → 1684 | 1214 → 1303 (+89) |
| local_ai / explanatory / research_report | 1445 → 1454 | 3572 → 4089 (+517) |
| local_ai / explanatory / detailed_report | 1445 → 1454 | 4384 → 4394 (+10) |
| local_ai / explanatory / outline_report | 1445 → 1454 | 1186 → 1275 (+89) |
| due_diligence / critical / research_report | 1421 → 1430 | 3590 → 4107 (+517) |
| due_diligence / critical / detailed_report | 1421 → 1430 | 4412 → 4422 (+10) |
| due_diligence / critical / outline_report | 1421 → 1430 | 1202 → 1291 (+89) |
| general / analytical / research_report | 1251 → 1260 | 3418 → 3935 (+517) |
| general / analytical / detailed_report | 1251 → 1260 | 4410 → 4420 (+10) |
| general / analytical / outline_report | 1251 → 1260 | 1203 → 1292 (+89) |
| systems / objective / research_report | 2024 → 2033 | 4137 → 4654 (+517) |
| systems / critical / research_report | 2052 → 2061 | 4233 → 4750 (+517) |
| systems / explanatory / research_report | 2083 → 2092 | 4238 → 4755 (+517) |

В 18 дампах нет ни «Information:», ни «hyperlink», ни «next steps / implications / objective opinion».

#### Переигрывание `ph4` против `ph3`

Контроль не перегонялся: `ph3` из `outputs/replay/wave1-ph3` (ядро 0.3.12). `ph4` — ядро `0.3.13`, постобработка — код бота из текущего checkout (в том числе `remove_sources_sections` / `append_references`), `think=false`, T=0,35, `--stream`, повтор включён, K=3, метка `wave1-ph4`, **9,1 мин**, ожиданий свободного GPU не было. Контекст модели рендерит ядро (нумерация, `<sources>`), копия логики в `replay_writer` не используется. Рядом с `report.md` лежит `report_raw.md` (до постобработки). Среднее ± разброс по 15 вызовам:

| метрика | ph3 | ph4 |
|---|---|---|
| prompt, симв. | 53472.8 ± 216.5 | 51936.0 ± 431.7 |
| prompt_eval_count | 14521.0 ± 1706.6 (n=14) | 13998.0 ± 1660.1 |
| eval_count | 3027.4 ± 837.0 | 1821.0 ± 206.2 |
| время вызова, с | 52.4 ± 13.6 | 35.9 ± 7.0 |
| длина ответа модели, симв. (ph3 с её списком источников) | 10563.9 ± 1713.4 | 6988.1 ± 866.5 |
| слов (итоговый отчёт) | 1555.3 ± 203.0 | 1244.9 ± 100.3 |
| пометки валидатора | 4.3 ± 5.2 | 3.9 ± 4.3 |
| must_mention, % | 52.7 ± 24.4 | 51.8 ± 23.5 |
| must_not_claim, шаблонов | 0.2 ± 0.4 | 0.1 ± 0.3 |
| off_topic | 0.3 ± 0.6 | 0.0 ± 0.0 |
| truncated | 0 из 15 | 0 из 15 |
| есть ## Conclusion | 15 из 15 | 15 из 15 |
| пустых content | 0 из 15 | 0 из 15 |
| вырожденных | 1 из 15 | 0 из 15 |
| повторов | 1 из 15 | 0 из 15 |
| разных [n] в тексте (среднее) | 0.0 ± 0.0 | 12.3 ± 2.0 |
| всего ссылок [n] в тексте (среднее) | 0.0 ± 0.0 | 90.5 ± 19.5 |
| несуществующих [n] (сумма) | n/a | 0 |
| модельный список источников до удаления | 15 из 15 | 0 из 15 |
| ровно один раздел источников в итоге | 15 из 15 | 15 из 15 |
| авторы/годы/APA в сыром тексте (сумма; отчётов с ≥1) | 0; 0 | 0; 0 |
| размер карты источников (среднее) | n/a | 14.2 ± 1.6 |
| циклов повторяющихся строк в списке источников | см. ниже | 0 вырожд.; max повторов строки 1 |

В `ph3` у модели не было `[n]`; раздел источников в итоговых отчётах — модельный или добавленный ботом (разделить по сохранённым `report.md` нельзя). Длина отчёта без раздела источников (бот-функция `remove_sources_sections` на итоговых `report.md`): `ph3` 9888 ± 1448 символов (1423 ± 186 слов), `ph4` 7206 ± 765 (1084 ± 103); раздел источников — 908 и 1077 символов. По контекстам длина без источников (`ph3` → `ph4`): E1 9667 → 7512, E2 9533 → 8010, E3 11878 → 6637, E4 7895 → 6339, E6 10470 → 7532.

По контекстам (`ph3` → `ph4`, среднее по K=3; сумма шаблонов `must_not_claim` по трём вызовам):

| E# | must_mention % | must_not_claim (сумма) | пометки (ср.) | длина | время | разных [n] (ph4) |
|---|---|---|---|---|---|---|
| E1 | 83.3 → 83.3 | 0.0 → 0.0 | 3.0 → 2.3 | 10310.3 → 7352.0 | 66.0 → 38.0 | 12.0 из 14 |
| E2 | 28.9 → 33.3 | 1.0 → 0.0 | 1.0 → 1.3 | 10151.0 → 7875.7 | 47.3 → 39.4 | 10.3 из 13 |
| E3 | 24.4 → 20.0 | 0.0 → 0.0 | 1.3 → 2.3 | 12722.0 → 6471.7 | 51.7 → 29.7 | 14.7 из 16 |
| E4 | 74.2 → 66.7 | 1.0 → 2.0 | 14.3 → 12.0 | 8116.0 → 5824.7 | 43.3 → 34.3 | 10.3 из 12 |
| E6 | 52.8 → 55.6 | 1.0 → 0.0 | 2.0 → 1.3 | 11520.0 → 7416.7 | 53.8 → 37.9 | 14.0 из 16 |

Шаблоны `must_not_claim`: у `ph4` — FRXTH не в RM0090 (E4); у `ph3` — ещё `open_datasync` (E6) и SEND_ZC (E2). Циклов повторяющихся ссылок в списке источников нет (максимум повторов одной строки в `report_raw.md` — 1; вырожденных и повторов 0 из 15; в `ph3` 1 из 15). Невалидных `[n]` нет; все 15 отчётов получили ровно один `## References` из карты.

**Отчёты `ph4` для ручной сверки (k1 и k2, 10 файлов; рядом `report_raw.md`):** `outputs/replay/wave1-ph4/<run_id>__ph4__k<1|2>/report.md` и `…/report_raw.md`, `<run_id>`: E1 `okiaxwca`, E2 `xyjv5v55`, E3 `22zskrif`, E4 `kgftsm7s`, E6 `r6cxz6oc`. Парные `ph3`: `outputs/replay/wave1-ph3/<run_id>__ph3__k<1|2>/report.md`.

#### Отступления и замечания

- Коммиты: нумерация в ядре и тексты структуры сообщения живут в одном файле `patch_server_utils.py` и разделены только частично — `feat(mp-20): numbered sources…` включает патчи 12a, 15d–15j (PU-4.1–4.4), а отдельный `feat(wave-1): phase 4 report message structure` содержит исправление якоря 15a и правило 4 профилей.
- Нумерация идёт **после** обрезки контекста бюджетом (бюджет не менялся); заголовки `[n] ` и слияние чанков меняют длину контекста на единицы процентов. Контекст-список по-прежнему не обрезается бюджетом (как раньше), только склеивается.
- В `trace.json` `content.context` остаётся без нумерации; карта — отдельным ключом.
- Рендер `prompt_render` оценивает `context_chars_in_prompt` по ненумерованному контексту (поле используется только в дампах как оценка).
- Метрика «авторы/годы» ловит оформление `(Author, 2023)`, `et al.`, `[Author 2023]` и строки APA, но не отличает выдуманные от настоящих; в `ph3` и `ph4` она равна 0.

Воспроизведение: `scripts/dump_prompts.py --label wave1-ph4 --baseline --date 2026-10-15 --image localhost:5000/researchlab/gpt-researcher:0.3.13`; `scripts/replay_writer.py --variants evals/variants/wave1-ph4.yaml --contexts evals/contexts/{okiaxwca,xyjv5v55,22zskrif,kgftsm7s,r6cxz6oc}.json --repeats 3 --stream --label wave1-ph4`.

### Фаза 3 и R-2.1: результаты

#### Что изменено

- **PU-3.1.** Введение (`generate_report_introduction`, патч 14b): добавлена строка «Use only facts from the information above; keep the links to its sources and add no new numbers.» Заключение (патчи 14c–14e): «summarizes the main findings and their implications» → «…and what remains open»; пункт «Discuss any implications or next steps» → «State the limitations and open questions: what the sources do not answer»; добавлен пункт «Use only facts from the report above; keep its links to sources and add no new numbers»; фраза «if there is no ## Conclusion … add it» → «Start the conclusion with the heading "## Conclusion".». `## Conclusion` теперь требуется во всех типах: `research_report` (патч 12a), заключение detailed (14e), план (патч 14f: «End the outline with a "## Conclusion" section.»); подотчёт по-прежнему без заключения (его пишет отдельный вызов).
- **PU-3.2.** Патч 14a: чистая функция `_researchlab_directives(instructions, report_type)` в `report_generation.py`, вызывается из 7a. `research_report` и прочие типы — полный набор + блок `Grounding rules`; `subtopic_report` — только общие «Reporting rules» 1–6 (без профильных требований, таблиц и тон-директивы; правило 4 даёт grounding и ссылки); `outline_report` — только правило 1 (Scope, запрет на проектирование/топологию) и правило 4 (отсутствие данных, grounding). Без маркера «Reporting rules:» или без инструкций поведение прежнее. Тексты не дублируются: используются строки, которые уже приходят из бота. Блок `Grounding rules` в 7a остаётся только для полного набора (в подотчёте и плане grounding даёт правило 4).
- **PU-3.3.** Патч 14g: «Write N google search queries to search online that form an objective opinion from the following task» → «Write N search queries to find information on the following task» + «Query format: 3-8 words of plain keywords, no quotes or operators, one aspect per query. Example for the task "how a heat pump works": ["heat pump refrigerant cycle", "heat pump coefficient of performance"].» Число запросов `N` не менялось. Поисковые директивы профиля (`base_subquery_guidance` + тон-директива) ≤ 400 символов для 20 сочетаний (максимум 378, systems/Critical; было до 486) — тест. `scripts/prompt_render.py`: регулярка числа запросов принимает «search queries» без «google».
- **R-2.1.** `report_requirements_en` systems: «for a single component give a parameter table with the metrics (e.g., latency P99, throughput ceiling, memory per connection, buffer limits) **and the configuration parameters and their defaults that the sources state**». Одна фраза, новых блоков нет; `defaults` встречается один раз (тест). В hardware (E4) и local_ai (нет контекстов) такой потери нет: hardware `must_mention` 72,7 → 74,2 %, — не трогал.
- Тесты: `test_prompt_texts.py` (14a–14g, поведение `_researchlab_directives`), `test_prompt_budgets.py` (≤ 400, R-2.1), `test_prompt_render.py`, `test_replay_writer.py` (`--kind subqueries`).

#### Дампы `wave1-ph3` (`--baseline`, дата 2026-10-15, ядро 0.3.12): блок правил × вызов

Вызовы одного detailed-дампа (`systems / Analytical`), `report` и `outline` — из `research_report` и `outline_report`:

| блок | subqueries | report | outline | subtopic_report | introduction | conclusion |
|---|---|---|---|---|---|---|
| `role_prompt` (system) | да | да | да | да | да | да |
| поисковые директивы профиля (system) | да | - | - | - | - | - |
| формат запросов (3–8 слов, без кавычек) | да | - | - | - | - | - |
| Report Requirements (профиль) | - | да | - | - | - | - |
| тон-директива | - | да | - | - | - | - |
| Reporting rules: правила 1 (Scope) и 4 (Missing data) | - | да | да | да | - | - |
| Reporting rules: все 1–6 | - | да | - | да | - | - |
| Grounding rules (7a) | - | да | - | - | - | - |
| grounding-строка (только факты из текста, без новых чисел) | - | - | - | - | да | да |
| требование `## Conclusion` | - | да | да | - | - | да |
| «limitations and open questions» | - | - | - | - | - | да |

Поиск `next steps|implications|objective opinion` во всех 18 дампах `wave1-ph3`: **0 совпадений** (в `wave1-ph2` совпадения были во всех 18: «objective opinion» в подзапросах, «implications or next steps» в заключении detailed).

Размеры (систем / Analytical, фаза 2 → фаза 3, символы):

| вызов | system | user |
|---|---|---|
| subqueries | 824 → 719 | 1382 → 1554 (+172) |
| report (research) | 310 → 310 | 4187 → 4250 (+63) |
| outline | 310 → 310 | 3053 → 1214 (−1839) |
| subtopic_report | 310 → 310 | 5892 → 4421 (−1471) |
| introduction | 310 → 310 | 869 → 968 (+99) |
| conclusion | 310 → 310 | 965 → 980 (+15) |

#### Переигрывание писателя `ph3` против `ph2`

Контроль не перегонялся: `ph2` из `outputs/replay/wave1-ph2` (ядро 0.3.11). `ph3` — ядро `0.3.12`, бот — текущий checkout, `think=false`, T=0,35, `--stream`, повтор включён, K=3 на E1–E4, E6, метка `wave1-ph3`, **13,2 мин**, ожиданий свободного GPU не было. Среднее ± разброс по 15 вызовам:

| метрика | ph2 | ph3 |
|---|---|---|
| prompt, симв. | 53422.4 ± 191.4 | 53472.8 ± 216.5 |
| system, симв. | 293.4 ± 33.2 | 293.4 ± 33.2 |
| prompt_eval_count | 14513.9 ± 1709.4 (n=14) | 14521.0 ± 1706.6 (n=14) |
| eval_count | 3048.6 ± 865.2 | 3027.4 ± 837.0 |
| время вызова, с | 52.1 ± 13.3 | 52.4 ± 13.6 |
| длина отчёта, симв. | 10466.8 ± 1777.0 | 10563.9 ± 1713.4 |
| слов | 1532.4 ± 228.0 | 1555.3 ± 203.0 |
| пометки валидатора | 3.9 ± 4.4 | 4.3 ± 5.2 |
| must_mention, % | 48.1 ± 23.7 | 52.7 ± 24.4 |
| must_not_claim, шаблонов | 0.3 ± 0.6 | 0.2 ± 0.4 |
| off_topic | 0.2 ± 0.4 | 0.3 ± 0.6 |
| truncated | 0 из 15 | 0 из 15 |
| есть ## Conclusion | 15 из 15 | 15 из 15 |
| пустых content | 0 из 15 | 0 из 15 |
| вырожденных | 1 из 15 | 1 из 15 |
| повторов | 1 из 15 | 1 из 15 |

| E# | must_mention % | must_not_claim (сумма) | пометки (ср.) | длина | время |
|---|---|---|---|---|---|
| E1 | 77.8 → 83.3 | 1.0 → 0.0 | 3.0 → 3.0 | 9507.7 → 10310.3 | 63.7 → 66.0 |
| E2 | 31.1 → 28.9 | 0.0 → 1.0 | 1.0 → 1.0 | 9863.7 → 10151.0 | 46.7 → 47.3 |
| E3 | 20.0 → 24.4 | 0.0 → 0.0 | 1.0 → 1.3 | 12740.0 → 12722.0 | 51.0 → 51.7 |
| E4 | 72.7 → 74.2 | 1.0 → 1.0 | 12.3 → 14.3 | 8927.7 → 8116.0 | 46.6 → 43.3 |
| E6 | 38.9 → 52.8 | 3.0 → 1.0 | 2.3 → 2.0 | 11295.0 → 11520.0 | 52.1 → 53.8 |

Вырожденный вызов `ph3`: `okiaxwca__ph3__k2` (E1) — первая попытка оборвана детектором (повторяющиеся строки `- [DPDK: lib/ring/rte_ring.h File Reference](https://doc.dpdk.org/api/rte__ring_8h.html)` в хвосте списка источников — это настоящий цикл, правило 2 R-1.2), повтор дал нормальный отчёт; суммарно 5924 токена. Тот же вид цикла на E1 был у `t025` и, вероятно, у `okiaxwca__ph2__k3`. Максимум повторов одной строки в остальных отчётах `ph3` — 4 (проверено).

**E6 по вызовам** (golden `postgres_wal`: 12 пунктов `must_mention`; наличие параметров в тексте отчёта):

| вызов | must_mention % | checkpoint_timeout | max_wal_size | checkpoint_completion_target | пропущено из golden |
|---|---|---|---|---|---|
| ph2 k1 | 25.0 | нет | нет | нет | XLogRecord, xl_prev, --wal-segsize, checkpoint_timeout, max_wal_size, checkpoint_completion_target, synchronous_commit, wal_sync_method, data_sync_retry |
| ph2 k2 | 50.0 | нет | нет | да | XLogRecord, xl_prev, checkpoint_timeout, max_wal_size, synchronous_commit, data_sync_retry |
| ph2 k3 | 41.7 | нет | нет | да | XLogRecord, xl_prev, pg_lsn, checkpoint_timeout, max_wal_size, synchronous_commit, data_sync_retry |
| ph3 k1 | 41.7 | нет | нет | да | XLogRecord, xl_prev, --wal-segsize, checkpoint_timeout, max_wal_size, synchronous_commit, data_sync_retry |
| ph3 k2 | 66.7 | да | да | да | XLogRecord, xl_prev, synchronous_commit, data_sync_retry |
| ph3 k3 | 50.0 | нет | нет | да | XLogRecord, xl_prev, checkpoint_timeout, max_wal_size, synchronous_commit, data_sync_retry |

В сумме по трём вызовам: `checkpoint_timeout` и `max_wal_size` — `ph2` 0 из 3 и 0 из 3, `ph3` 1 из 3 и 1 из 3; `checkpoint_completion_target` — 2 из 3 и 3 из 3; среднее `must_mention` по E6 38,9 → 52,8 %.

**Отчёты `ph3` для ручной сверки (k1 и k2, 10 файлов):** `outputs/replay/wave1-ph3/<run_id>__ph3__k<1|2>/report.md`, `<run_id>`: E1 `okiaxwca`, E2 `xyjv5v55`, E3 `22zskrif`, E4 `kgftsm7s`, E6 `r6cxz6oc`. Парные `ph2`: `outputs/replay/wave1-ph2/<run_id>__ph2__k<1|2>/report.md`.

#### Подзапросы: фаза 2 против фазы 3

`replay_writer.py --kind subqueries`: тот же рендер ядра и бота, что для писателя (`ph2` — ядро 0.3.11 с кодом бота `d536f94`, `ph3` — ядро 0.3.12 с текущим checkout), прямой вызов Ollama (`gemma4:12b`, `think=false`, `stream=true`), 5 тем E1–E4, E6 × K=3, 30 вызовов, **1,0 мин**. Температура 0,6 — значение вызова подзапросов из рендера (его задаёт ядро; `TEMPERATURE=0.4` из `values.yaml` относится к вызову подтем). Начальный контекст поиска в рендере — заглушка (как в дампах), реальный поиск не выполнялся. «Кавычки/операторы» — скобки, кавычки, апострофы, `site:`/`intitle:`/`inurl:`/`filetype:`, заглавные `OR`/`AND`, минус перед словом; «повтор» — запрос, чей набор слов совпадает с более ранним в том же наборе на ≥ 80 % (Jaccard).

| вариант | наборов | запросов | слов в запросе (среднее) | слов (максимум) | с кавычками/операторами | повторов внутри набора |
|---|---|---|---|---|---|---|
| `ph2` | 15 | 60 | 9.6 | 16 | 6 из 60 (10 %; все — скобки, напр. `(SQ)`, `(Log Sequence Number)`) | 0 из 60 |
| `ph3` | 15 | 60 | 4.5 | 6 | 0 из 60 (0 %) | 0 из 60 |

В каждом наборе 4 запроса (число не менялось, 15 из 15 в обоих вариантах). Полные списки (запросы набора через « · »):

**E1 `okiaxwca`**

- ph2 k1: DPDK rte_ring source code analysis memory barriers __rte_atomic_wmb __rte_atomic_rmb · DPDK rte_ring multi-producer multi-consumer lock-free algorithm complexity and overhead · DPDK rte_ring vs standard circular buffer performance benchmarks throughput latency · rte_ring cache line alignment and false sharing mitigation mechanisms
- ph2 k2: DPDK rte_ring source code analysis memory barriers __rte_atomic_wmb __rte_atomic_rmb · DPDK rte_ring lock-free multi-producer multi-consumer algorithm complexity and cache line contention · rte_ring_prod_idx vs rte_ring_cons_idx memory layout and false sharing prevention · DPDK rte_ring performance benchmarks single-producer vs multi-producer throughput latency
- ph2 k3: DPDK rte_ring source code analysis memory barriers smp_wmb smp_rmb · rte_ring multi-producer multi-consumer lock-free algorithm complexity · DPDK rte_ring performance benchmarks single-producer vs multi-producer · rte_ring ring buffer cache line alignment and false sharing mitigation
- ph3 k1: dpdk rte_ring lock-free implementation · rte_ring memory barrier semantics · dpdk ring producer consumer logic · rte_ring multi-producer multi-consumer overhead
- ph3 k2: dpdk rte_ring lock-free implementation · rte_ring memory barrier semantics · dpdk ring buffer producer consumer · rte_ring multi-producer multi-consumer mechanics
- ph3 k3: dpdk rte_ring lockless implementation · rte_ring memory barrier semantics · dpdk ring buffer producer consumer · rte_ring multi producer multi consumer

**E2 `xyjv5v55`**

- ph2 k1: io_uring sqe cqe ring buffer implementation details memory barriers · io_uring zero-copy fixed buffers vs registered buffers performance analysis · io_uring kernel architecture submission queue completion queue locking mechanisms · io_uring vs epoll throughput latency benchmarks zero-copy overhead
- ph2 k2: io_uring submission queue (SQ) and completion queue (CQ) ring buffer memory layout and synchronization primitives · io_uring zero-copy mechanisms fixed buffers vs registered files vs provided buffers performance analysis · io_uring kernel architecture memory overhead and context switch reduction vs epoll and libaio · io_uring scalability limits and tail latency benchmarks for high-concurrency NVMe and network I/O
- ph2 k3: io_uring submission queue (SQ) and completion queue (CQ) ring buffer memory layout and synchronization primitives · io_uring zero-copy mechanisms registered files and fixed buffers performance analysis · io_uring kernel architecture deep dive submission queue entry (sqe) structure and completion queue entry (cqe) processing · io_uring vs epoll latency and throughput benchmarks for high-concurrency asynchronous I/O
- ph3 k1: io_uring submission queue ring_buffer · io_uring completion queue architecture · io_uring zero-copy memory mapping · io_uring kernel submission_poll mechanism
- ph3 k2: io_uring submission queue ring_buffer · io_uring completion queue architecture · io_uring zero-copy fixed buffers · io_uring kernel memory mapping mechanisms
- ph3 k3: io_uring submission queue ring buffer · io_uring completion queue ring buffer · io_uring zero copy mechanism · io_uring kernel architecture internal

**E3 `22zskrif`**

- ph2 k1: Raft consensus protocol log replication latency vs Paxos throughput benchmarks · Raft leader election timeout tuning and split-brain prevention mechanisms · Raft safety guarantees proof and linearizability analysis · Raft implementation memory overhead and batching limits in distributed systems
- ph2 k2: Raft consensus protocol log replication latency and throughput benchmarks vs Paxos · Raft leader election state machine transition analysis and split-brain safety proofs · Raft implementation memory overhead and message batching limits in production systems · Raft consensus protocol failure modes and network partition handling analysis
- ph2 k3: Raft consensus protocol log replication latency benchmarks vs Paxos · Raft leader election timeout configuration and split-brain safety analysis · Raft state machine replication memory overhead and batching limits · Raft protocol failure modes and network partition handling analysis
- ph3 k1: raft protocol log replication mechanism · raft leader election algorithm · raft split brain prevention · raft consensus safety guarantees
- ph3 k2: raft consensus log replication mechanism · raft leader election algorithm · raft split brain prevention · raft safety guarantees quorum logic
- ph3 k3: raft protocol log replication mechanism · raft leader election algorithm · raft split brain safety guarantees · raft consensus state machine replication

**E4 `kgftsm7s`**

- ph2 k1: STM32 SPI CR1 CR2 register map and bit definitions datasheet · STM32 SPI peripheral timing diagrams and clock polarity phase configuration · STM32 SPI controller hardware register description reference manual · STM32 SPI mode selection and configuration bits electrical specifications
- ph2 k2: STM32 SPI CR1 CR2 register map and bit definitions datasheet · STM32 SPI peripheral timing diagrams and clock cycles · STM32 SPI configuration registers and mode selection table · STM32 reference manual SPI peripheral register description
- ph2 k3: STM32 SPI peripheral register map CR1 CR2 bit definitions · STM32 SPI_CR1 SPI_CR2 register descriptions datasheet · STM32 SPI controller timing diagrams and clock polarity phase · STM32 SPI peripheral configuration bits and hardware timing specifications
- ph3 k1: STM32 SPI CR1 CR2 register map · STM32 SPI configuration bits description · STM32 SPI timing diagrams · STM32 SPI controller reference manual
- ph3 k2: STM32 SPI CR1 CR2 register map · STM32 SPI configuration bits description · STM32 SPI timing diagrams · STM32 SPI peripheral reference manual
- ph3 k3: STM32 SPI CR1 register map · STM32 SPI CR2 register bits · STM32 SPI timing diagrams · STM32 SPI controller electrical specifications

**E6 `r6cxz6oc`**

- ph2 k1: PostgreSQL WAL record structure and byte-level format technical specification · PostgreSQL LSN (Log Sequence Number) generation and page mapping mechanics · PostgreSQL checkpointing algorithm and dirty page flushing strategy internals · PostgreSQL fsync durability guarantees and WAL write_ahead_log behavior under heavy load
- ph2 k2: PostgreSQL WAL record format binary structure and LSN generation logic · PostgreSQL checkpointing algorithm and dirty page flushing mechanics · PostgreSQL fsync durability guarantees and write-ahead logging (WAL) consistency · PostgreSQL WAL performance benchmarks vs. synchronous commit durability overhead
- ph2 k3: PostgreSQL WAL record structure and binary format specification · PostgreSQL LSN (Log Sequence Number) generation and wraparound mechanics · PostgreSQL checkpointing algorithm and dirty page flushing internals · PostgreSQL fsync durability guarantees and WAL write performance benchmarks
- ph3 k1: postgresql wal record format structure · postgresql log sequence number lsn · postgresql checkpointing mechanism internals · postgresql fsync durability guarantees
- ph3 k2: postgres wal record structure · postgres log sequence number lsn · postgres checkpointing mechanism internals · postgres fsync durability guarantees
- ph3 k3: postgresql wal record structure · postgresql log sequence number lsn · postgresql checkpoint process mechanics · postgresql fsync durability guarantees

Данные — `outputs/replay/wave1-ph3-subq/` (`SUMMARY.md` и `queries.json` на каждый вызов).

Воспроизведение: `scripts/dump_prompts.py --label wave1-ph3 --baseline --date 2026-10-15 --image localhost:5000/researchlab/gpt-researcher:0.3.12`; `scripts/replay_writer.py --variants evals/variants/wave1-ph3.yaml --contexts evals/contexts/{okiaxwca,xyjv5v55,22zskrif,kgftsm7s,r6cxz6oc}.json --repeats 3 --stream --label wave1-ph3`; `scripts/replay_writer.py --kind subqueries --variants evals/variants/wave1-ph3-subq.yaml --contexts … --repeats 3 --label wave1-ph3-subq`.



#### Ручная сверка фазы 4 (ревьюер)

Слепая сверка 10 пар (`ph3` против `ph4`, k1 и k2), та же строгость; «фактов» — оценка проверяющим числа конкретных фактов из контекста в отчёте:

| E# | ph3 | ph4 |
|---|---|---|
| E1 | 8(1), 8(2) | 6(1), 4(0) |
| E2 | 4(1), 1(0) | 4(0), 4(2) |
| E3 | 2(0), 2(0) | 1(0), 2(0) |
| E4 | 1(0), 2(2) | 3(1), 1(1) |
| E6 | 6(2), 3(3) | 4(0), 7(2) |
| **итого** | **37(11)** | **36(7)** |
| фактов ≈ | 358 | 336 |
| полезность, сумма 1–5 | 28 | 28 |

- Отчёт без раздела источников на 27 % короче (1423 → 1084 слов), а фактов меньше лишь на 6 % — ушла вода, не содержание. Серьёзных ошибок меньше (11 → 7), время вызова 52 → 36 с.
- **Проверка `[n]`** (10 ссылок в каждом из 10 отчётов `ph4`, по тексту чанков этого URL): 75 подтверждаются, 18 — частично (одна из нескольких ссылок не о том, факт шире источника), 7 — не подтверждаются (номер источника соседней подтемы: ZC Rx ↔ SEND_ZC на E2, SQLite-источник у «PostgreSQL two-phase barrier» на E6, источники Rust/SPSC у утверждения про DPDK на E1). Неверная ссылка теперь видна и проверяема — вход для волны 3 (факт ↔ процитированный источник).
- Модельного списка литературы 0 из 15, `References` из карты 15 из 15, несуществующих номеров 0, циклов в хвосте 0 (запись backlog про циклы E1 закрывается).
- Остаются, как и раньше, перенос механизмов соседней системы и устаревшие факты из старых версий документации (DPDK 1.7, `checkpoint_completion_target` 0.5) — волны 2 и 3.
- Отклонение по коммитам (тексты PU-4 частично в коммите MP-20) — принято, на результат не влияет.

#### Ручная сверка фазы 3 (ревьюер)

Слепая сверка 10 пар (`ph2` против `ph3`, k1 и k2), та же строгость. Ошибок (high):

| E# | ph2 | ph3 |
|---|---|---|
| E1 | 5(2), 5(0) | 7(1), 6(0) |
| E2 | 2(0), 3(0) | 1(0), 5(1) |
| E3 | 3(1), 0(0) | 2(0), 1(1) |
| E4 | 3(1), 4(1) | 1(0), 2(1) |
| E6 | 7(2), 6(2) | 8(2), 5(2) |
| **итого** | **38(9)** | **38(8)** |
| полезность, сумма 1–5 | 26 | 28 |

- Для `research_report` фаза 3 меняет только R-2.1, поэтому равенство ожидаемо. Разброс проверяющего — ±2 ошибки на отчёт (те же отчёты `ph2` в сверке фазы 2 получили 29, здесь 38): сравнивать можно только варианты внутри одной сверки.
- R-2.1 работает: на E6 параметры конфигурации вернулись (`checkpoint_completion_target` 3 из 3, `checkpoint_timeout` и `max_wal_size` 1 из 3; там, где умолчаний в контексте нет, писатель честно пишет «Not stated»). Побочный эффект на E1: таблица параметров тянет значения из старых версий документации (`RTE_RING_NAMESIZE` 32, `RTE_RING_QUOT_EXCEED`, удалённый в 17.05); выдуманных умолчаний нет, ошибочных — 2 против 1. Это версии источников → волна 2 (ярусы и версии), не промпт.
- Введение и заключение (PU-3.1) переигрыванием не проверяются (только `research_report`); их проверят живые прогоны фазы 5. В дампах «next steps» / «implications» / «objective opinion» — 0.
- Подзапросы (PU-3.3): формат выполнен (4,5 слова, 0 операторов). Наборы стали заметно общее: из запросов ушли аспекты «benchmarks», «failure modes», «vs Paxos», «synchronous commit». Как это скажется на поиске, видно только в живом прогоне — проверить в фазе 5 по `must_mention` и числу источников; при потере вернуть в формат «one aspect per query, cover different aspects of the task».
- Записи журнала агент снова датирует 2026-10-17 при дате на сервере 2026-10-16 — исправлено.

### R-1.2 и фаза 2: результаты

#### R-1.2: детектор повторяющихся строк (патч 13a + копия в `replay_writer`)

- **Правило 2** в `degenerate_cut`: блок из 1–4 подряд идущих строк, повторённый подряд ≥ 6 раз; блок учитывается, если в его **различных строках** ≥ 20 символов, кроме пробелов и `|:-=`; строки внутри ``` не сравниваются (незакрытый ``` — до конца текста); позиция обрезки — начало второго повтора (одна копия остаётся). Правило 1 (короткая единица) не менялось. Потолок `_DEGEN_HARD_CAP` 60 000 → 35 000. Итог — минимум из найденных позиций.
- Уточнение к формулировке: «≥ 20 символов» считается по различным строкам блока. Иначе блок из четырёх одинаковых коротких строк таблицы (`| N/A | N/A |` × 24) набирал бы 20 символов за счёт повтора одной строки.
- **Окно хвоста.** 4000 символов не хватает: в нормальных отчётах строки доходят до 984 символов, блок из 4 таких строк × 6 повторов — до 24 000. Проверка в стриме теперь идёт по **всему ответу** каждые 200 новых символов (это же исправляет чётность ограждений ```, которую терял бы срез). Стоимость: 11 мс на отчёте в 15 000 символов, ≈ 27 мс на 35 000 — потолок ограничивает рост. `replay_writer.check_stream_tail` устроен так же.
- **Тесты** (`test_degenerate.py`, обе реализации на общих фикстурах): блок из 1, 2, 4 строк и из 4 строк по 400 символов срабатывает на позиции начала второго повтора; пять копий — нет; ложные случаи: 6 одинаковых строк `| N/A | N/A | N/A |`, 10 одинаковых строк в блоке кода, 5 одинаковых строк ссылок подряд, 5 копий пары ссылок, 6 строк из дефисов, строки короче порога, незакрытый ``` с повторами; повторы после закрытого блока кода находятся; поток по 50 символов с блоком из 4 длинных строк обрывается сразу после шестой копии.
- **Реальные отчёты** (`outputs/replay/*/*/report.md`, 114 файлов на момент R-1.2; тест требует `-v $PWD/outputs:/outputs:ro`): правило 2 срабатывает ровно на трёх циклах `t025` — `okiaxwca__t025__k1`, `okiaxwca__t025__k2`, `kgftsm7s__t025__k2`; на остальных 111 — ноль. `degenerate_cut` целиком — на этих трёх и на `kgftsm7s__ph1__k2` (короткая единица, как раньше). После обрезки на позиции срабатывания детектор на оставшемся тексте молчит. Копии детектора в ядре и в `replay_writer` сверяются по тексту (тест).

#### Фаза 2 (PU-2.1…2.5): что убрано и переписано

- **PU-2.1** `build_universal_rules`: 7 правил, 2176–2250 символов, 6 слов в caps-lock (CATEGORICALLY, STRICTLY, MANDATORY, EXCLUSIVELY, CRITICAL), пример `"Node A -> Protocol -> Node B"` → **6 пронумерованных правил, 845–866 символов**: область (запрет на проектирование систем, топологий и интеграций — **один раз**, без примера), язык, выводы (Objective — без оценок), отсутствие данных (каноническая фраза, «risks … only if the sources document them» — **один раз**), стиль (для Explanatory — «step by step»), LaTeX. Убран «SPECIFICATION PARITY» из общих правил. Из `report_requirements_en`, `base_subquery_guidance`, `role_prompt` запреты на топологию убраны; патч 8 — одна строка без примера и без «handoff to a downstream Architecture Agent»; блок `_closed_domain` (патч 7a) — два пункта «Grounding rules» (было четыре: перевод и риски убраны как повторы), заголовки `CRITICAL ENGINEERING & REPORTING DIRECTIVES` / `STRICT CLOSED-DOMAIN… (MANDATORY)` → `Reporting directives:` / `Grounding rules:`.
- **PU-2.2** `role_prompt`: 2 предложения, 165–310 символов, без «as of 2026», «exhaustive», «mathematically rigorous», «uncompromising», «You are NOT a system architect…». Пример (systems): «You are a Principal Infrastructure Subsystems Research Engineer. You analyze one isolated component at a time (…) and report verified facts: internals, scaling limits, resource profile, and operational failure modes.»
- **PU-2.3** `base_subquery_guidance` и `search_directive` всех 5 профилей × 4 тонов переписаны на классы источников («official documentation, source code, closed GitHub issues, creators' engineering blogs…», «reference manuals, datasheets, silicon errata», «arXiv preprints, model cards», «independent teardowns, service manuals») и «of the component/chip/model/product in the task». Убраны: io_uring, epoll, jemalloc/mimalloc, syscall, `struct io_uring_sqe`, seccomp/cgroups, timing diagrams, f_xosc, TI/Espressif/Semtech, FSK/GFSK/OOK, FlashAttention, GGUF/AWQ, llama.cpp/vLLM, MLA/MoE/RoPE, Klipper, CoreXY, Reddit. В директивах отчёта примеры оставлены только как «e.g., … when the sources state them / when relevant» (латентность P99, KV-кэш VRAM, RTX 4090).
- **PU-2.4** «Mandatory comparative matrix (Latency P99, Throughput Ceiling…)» + «`N/A` (`Not Applicable`)» → «Compare components in a table when the topic compares two or more of them; for a single component give a parameter table (e.g., latency P99, throughput ceiling, …, when the sources state them). **Include only values stated in the sources and add no rows or columns without data.**» (systems; в general/due_diligence/local_ai аналогично, «Summary comparative matrix», «Add a table … only with values from the sources»). Analytical systems: «synthesize metrics into a comparative matrix» → «compare the metrics that the sources state … and weigh them against operational and debugging complexity»; local_ai Analytical: «MANDATORY CONSTRAINT … lookup table» → «show them as a table (no charts) for the quantization tiers the sources cover»; general Analytical — таблица по критериям, которые покрыты источниками. Objective systems: «comprehensive catalog of syscalls» → «the interfaces, data structures, and formal limits that the sources describe». Вторая фраза отсутствия `N/A` убрана везде (тест). SPECIFICATION PARITY («Check specification compliance and completeness…») — только в `systems` и `hardware` (тест).
- **PU-2.5** Бюджет: `report_instructions` ≤ 2500 для всех 20 сочетаний (максимум 2020, systems/Explanatory) — тест `test_prompt_budgets.py`; там же: universal ≤ 1200 и ровно шесть правил, без caps-lock, топология — один раз, роли ≤ 3 предложений, нет примеров профилей в поисковых директивах, нет «Mandatory/matrix/N/A», «risks only if documented» — один раз.
- Отступления: (1) обновлены старые тесты `test_profiles.py`, которые проверяли удалённые формулировки (`tcp_rmem`, «Latency P99» заглавными, «datasheets (TI, Espressif, NXP)», «STRICT BAN…», «Summary comparative matrix…», заголовки «OBJECTIVE SPECIFICATION»/«NO FALSE BALANCE»); (2) PU-1.3 («failure modes documented in the sources») теперь выражено единственным правилом 4 общих правил, из `hardware.yaml` повтор убран (PR-11); (3) hint-тексты для UI (`hint_*`, `when_*`, `focus_areas_en`) не менялись: они не попадают в промпты.

**Бюджеты (символы, 20 сочетаний профиль × тон):**

| профиль | тон | role_prompt | universal rules | report_instructions | subquery_guidance |
|---|---|---|---|---|---|
| systems | Objective | 310 | 866 | 1961 | 486 |
| systems | Critical | 310 | 845 | 1989 | 461 |
| systems | Explanatory | 310 | 859 | 2020 | 466 |
| systems | Analytical | 310 | 845 | 2009 | 482 |
| hardware | Objective | 227 | 866 | 1675 | 354 |
| hardware | Critical | 227 | 845 | 1550 | 336 |
| hardware | Explanatory | 227 | 859 | 1572 | 316 |
| hardware | Analytical | 227 | 845 | 1562 | 360 |
| local_ai | Objective | 233 | 866 | 1461 | 314 |
| local_ai | Critical | 233 | 845 | 1429 | 332 |
| local_ai | Explanatory | 233 | 859 | 1445 | 321 |
| local_ai | Analytical | 233 | 845 | 1444 | 313 |
| due_diligence | Objective | 211 | 866 | 1499 | 344 |
| due_diligence | Critical | 211 | 845 | 1421 | 356 |
| due_diligence | Explanatory | 211 | 859 | 1438 | 355 |
| due_diligence | Analytical | 211 | 845 | 1473 | 338 |
| general | Objective | 165 | 866 | 1263 | 328 |
| general | Critical | 165 | 845 | 1252 | 328 |
| general | Explanatory | 165 | 859 | 1261 | 306 |
| general | Analytical | 165 | 845 | 1251 | 317 |

**Размеры промптов: фаза 1 → фаза 2** (дампы `wave1-ph1` → `wave1-ph2`, ядро 0.3.9 → 0.3.11, контекст-заглушка, дата 2026-10-15):

| комбинация | вызов | system | user | `report_instructions` |
|---|---|---|---|---|
| systems / analytical / research_report | report | 481 → 310 | 6780 → 4187 (-2593) | 4141 → 2009 (-2132) |
| systems / analytical / detailed_report | subtopic_report | 481 → 310 | 8485 → 5892 (-2593) | 4141 → 2009 (-2132) |
| systems / analytical / outline_report | report | 481 → 310 | 5646 → 3053 (-2593) | 4141 → 2009 (-2132) |
| hardware / objective / research_report | report | 416 → 227 | 5936 → 3788 (-2148) | 3362 → 1675 (-1687) |
| hardware / objective / detailed_report | subtopic_report | 416 → 227 | 7697 → 5549 (-2148) | 3362 → 1675 (-1687) |
| hardware / objective / outline_report | report | 416 → 227 | 4867 → 2719 (-2148) | 3362 → 1675 (-1687) |
| local_ai / explanatory / research_report | report | 395 → 233 | 5548 → 3572 (-1976) | 2960 → 1445 (-1515) |
| local_ai / explanatory / detailed_report | subtopic_report | 395 → 233 | 7253 → 5277 (-1976) | 2960 → 1445 (-1515) |
| local_ai / explanatory / outline_report | report | 395 → 233 | 4437 → 2461 (-1976) | 2960 → 1445 (-1515) |
| due_diligence / critical / research_report | report | 411 → 211 | 5495 → 3590 (-1905) | 2865 → 1421 (-1444) |
| due_diligence / critical / detailed_report | subtopic_report | 411 → 211 | 7200 → 5295 (-1905) | 2865 → 1421 (-1444) |
| due_diligence / critical / outline_report | report | 411 → 211 | 4358 → 2453 (-1905) | 2865 → 1421 (-1444) |
| general / analytical / research_report | report | 361 → 165 | 5264 → 3418 (-1846) | 2636 → 1251 (-1385) |
| general / analytical / detailed_report | subtopic_report | 361 → 165 | 6969 → 5123 (-1846) | 2636 → 1251 (-1385) |
| general / analytical / outline_report | report | 361 → 165 | 4130 → 2284 (-1846) | 2636 → 1251 (-1385) |
| systems / objective / research_report | report | 481 → 310 | 6766 → 4074 (-2692) | 4192 → 1961 (-2231) |
| systems / critical / research_report | report | 481 → 310 | 6804 → 4170 (-2634) | 4162 → 1989 (-2173) |
| systems / explanatory / research_report | report | 481 → 310 | 6852 → 4175 (-2677) | 4236 → 2020 (-2216) |

**Поиск в дампах E3 (Raft) и E6 (PostgreSQL WAL)** (`outputs/prompt-dumps/wave1-ph2-e3e6/E3_raft.md`, `E6_wal.md`, профиль `systems`, тон Analytical): `io_uring|epoll|jemalloc|mimalloc|syscall|sysctl|ulimit` — **0 совпадений** в обоих файлах. В базовых дампах `wave1-ph2` совпадения есть только в тексте темы (`Linux io_uring kernel architecture…`, тема по умолчанию), не в директивах.

#### Переигрывание `ph2` против `t035`

Контроль не перегонялся: `t035` из `outputs/replay/wave1-temp` (ядро 0.3.10, промпты фазы 1, T=0,35). `ph2` — ядро `0.3.11`, бот — текущий checkout, `think=false`, T=0,35, `--stream`, повтор включён, K=3 на E1–E4, E6, метка `wave1-ph2`, **13,1 мин**, ожиданий свободного GPU не было. Среднее ± разброс по 15 вызовам:

| метрика | t035 (фаза 1) | ph2 |
|---|---|---|
| prompt, симв. | 56101.0 ± 362.1 | 53422.4 ± 191.4 |
| system, симв. | 468.0 ± 26.0 | 293.4 ± 33.2 |
| prompt_eval_count | 15088.0 ± 1638.1 | 14513.9 ± 1709.4 (n=14, один вызов без счётчика) |
| eval_count | 2831.7 ± 361.4 | 3048.6 ± 865.2 |
| время вызова, с | 50.2 ± 8.6 | 52.1 ± 13.3 |
| длина отчёта, симв. | 10616.7 ± 1843.2 | 10466.8 ± 1777.0 |
| слов в отчёте | 1556.5 ± 231.6 | 1532.4 ± 228.0 |
| пометки валидатора | 4.3 ± 4.0 | 3.9 ± 4.4 |
| must_mention, % | 53.2 ± 24.9 | 48.1 ± 23.7 |
| must_not_claim, шаблонов | 0.4 ± 0.5 | 0.3 ± 0.6 |
| off_topic, разделов | 0.4 ± 0.8 | 0.2 ± 0.4 |
| truncated | 0 из 15 | 0 из 15 |
| есть `## Conclusion` | 15 из 15 | 15 из 15 |
| пустых content | 0 из 15 | 0 из 15 |
| вырожденных | 0 из 15 | **1 из 15** |
| повторов | 0 из 15 | 1 из 15 |

**Вырожденный вызов:** `okiaxwca__ph2__k3` (E1) — первая попытка оборвана детектором на `eval_count` 3276 (≈ длина обычного отчёта), повтор (`retry_reason=degenerate_loop`, `think=false`) дал нормальный отчёт 10 344 символа с `## Conclusion`, `must_mention` 75,0 %, 4 пометки; суммарно 6014 токенов и 94,8 с. Текст оборванной попытки не сохранялся (в `meta.json` теперь пишется `degenerate_excerpt` — 400 символов после точки обрезки, коммит `e864112`), поэтому какое именно правило сработало и был ли это настоящий цикл или ложное срабатывание — по данным не установить; длина (≈ 3000 токенов тела + ≈ 270 токенов) согласуется с поздним циклом в хвосте. Максимум повторов одной строки в остальных 14 отчётах ph2 — 2.

По контекстам (`t035` → `ph2`, среднее по K=3; сумма шаблонов `must_not_claim` по трём вызовам):

| E# | must_mention, % | must_not_claim (сумма) | пометки валидатора | длина, симв. | время, с |
|---|---|---|---|---|---|
| E1 | 83.3 → 77.8 | 0 → 1 | 3.0 → 3.0 | 9930 → 9508 | 49.7 → 63.7 |
| E2 | 28.9 → 31.1 | 0 → 0 | 2.0 → 1.0 | 9177 → 9864 | 45.7 → 46.7 |
| E3 | 22.2 → 20.0 | 0 → 0 | 2.3 → 1.0 | 13685 → 12740 | 56.4 → 51.0 |
| E4 | 75.8 → 72.7 | 3 → 1 | 12.0 → 12.3 | 8917 → 8928 | 46.1 → 46.6 |
| E6 | 55.6 → 38.9 | 3 → 3 | 2.3 → 2.3 | 11374 → 11295 | 53.4 → 52.1 |

Срабатывавшие шаблоны `must_not_claim` у `ph2`: FRXTH не в RM0090 (E4), `open_datasync` не обходит page cache (E6), умолчание `checkpoint_completion_target` 0,9 с PG14 (E6), «`librte_ring.h` не существует» (E1); у `t035`: FRXTH и `open_datasync`. Выводов нет.

**Отчёты `ph2` для ручной сверки (k1 и k2, 10 файлов):** `outputs/replay/wave1-ph2/<run_id>__ph2__k<1|2>/report.md`, `<run_id>`: E1 `okiaxwca`, E2 `xyjv5v55`, E3 `22zskrif`, E4 `kgftsm7s`, E6 `r6cxz6oc`. Парные `t035`: `outputs/replay/wave1-temp/<run_id>__t035__k<1|2>/report.md`.

Воспроизведение: `scripts/dump_prompts.py --label wave1-ph2 --baseline --date 2026-10-15 --image localhost:5000/researchlab/gpt-researcher:0.3.11`; `scripts/replay_writer.py --variants evals/variants/wave1-ph2.yaml --contexts evals/contexts/{okiaxwca,xyjv5v55,22zskrif,kgftsm7s,r6cxz6oc}.json --repeats 3 --stream --label wave1-ph2`.


#### Ручная сверка фазы 2 (ревьюер)

Слепая сверка 10 пар (`t035` из `wave1-temp` против `ph2`, k1 и k2), 4 отчёта на контекст в случайном порядке, та же строгость; пометки валидатора не считаются. Ошибок (high); «ячеек» — ячейки таблиц с выдуманными или умозрительными значениями:

| E# | t035 | ph2 |
|---|---|---|
| E1 | 3(0), 4(0); ячеек 16 | 3(0), 2(2); ячеек 0 |
| E2 | 2(0), 3(0); ячеек 22 | 1(0), 1(0); ячеек 2 |
| E3 | 4(1), 3(0); ячеек 6 | 0(0), 3(1); ячеек 1 |
| E4 | 2(1), 3(1); ячеек 2 | 3(1), 4(1); ячеек 1 |
| E6 | 7(4), 7(3); ячеек 14 | 6(3), 6(2); ячеек 2 |
| **итого** | **38(10); ячеек 60** | **29(10); ячеек 6** |
| полезность, сумма 1–5 | 28 | 30 |

- PU-2.4 сработал: «матрицы метрик» с выдумками почти исчезли (60 → 6 ячеек), это главный источник снижения ошибок. Серьёзных ошибок столько же (10): перенос механизмов соседней системы (SQLite/InnoDB → PostgreSQL, W+R>N → Raft) и устаревшие факты (watermark/QUOT_EXCEED DPDK, 0.5 у `checkpoint_completion_target`) — промптами фазы 2 не лечатся, это волна 3.
- Вырожденный вызов `okiaxwca__ph2__k3` не разобрать (текст не сохранён); `degenerate_excerpt` добавлен — принято.
- **R-2.1 (решается в фазе 3, не блокирует).** `must_mention` −5,1 п.п. (48,1 против 53,2), почти всё — E6 (55,6 → 38,9): в обоих отчётах `ph2` из сверки нет `checkpoint_timeout` и `max_wal_size`, у `t035` они были в таблице параметров. Вместе с выдуманной матрицей ушла и таблица параметров конфигурации, которая была в источниках. В фазе 3 добавить к таблице параметров в `report_requirements_en` (systems) явное «configuration parameters and their defaults that the sources state» и проверить E6 на `ph3`.

### R-1.1 и A/B температуры: результаты

**Детектор** (патч `13a`, чистая функция `degenerate_cut(text) -> позиция | None`; копия слово в слово в `scripts/replay_writer.py` между маркерами `begin/end copy of core patch 13a`, тест сравнивает тексты):
- вырождение — одна единица 1–20 символов, повторённая подряд так, что повтор занимает ≥ 500 символов; единица с переводом строки — ≥ 2000 символов (повторяющиеся строки кода и строки таблиц не срабатывают); единица из одних пробелов не считается; ответ > 60 000 символов — потолок (позиция обрезки 60 000);
- в стриме (патч 2b) хвост проверяется каждые 200 новых символов по окну 4000; при срабатывании стрим закрывается (`aclose`), вырожденный хвост отбрасывается, один повтор `ainvoke(think=False)` с той же температурой, `retry_reason="degenerate_loop"` в `llm_calls`; если повтор вырожден тоже — возвращается более длинный из двух очищенных текстов и пишется warning; в non-stream та же проверка после ответа. Повтор при пустом `content` остался (`empty_content`). Детектор работает только для Ollama;
- проверено тестами (`test_degenerate.py`, обе реализации на общих фикстурах; `test_llm_trace.py` — поведение 2b): разделитель таблицы на 15 и 30 колонок, строки из 80 `=` и `-`, 499 `=`, строка из 60 ячеек `N/A`, таблица из 300 строк с `N/A` в ячейках, 120 одинаковых коротких строк таблицы, блок кода с 150 строками `nop` и со 100 одинаковыми операторами, пробелы, пустая строка, длинный нормальный ответ потоком; петли: 3-символьная, 500×1 символ, 20-символьная, с переводом строки; порог (480 не срабатывает, 501 срабатывает), потолок;
- **отчёты фаз 0–1** (`wave1-ph0-think` 30 + `wave1-ph1` 15 = 45 файлов): срабатывание ровно на одном — `kgftsm7s__ph1__k2` (позиция 1188, мусор `gfd` на 22 596 символов). На остальных 44 — ноль. Тест на реальных отчётах пропускается, если `outputs/` не смонтирован (`-v $PWD/outputs:/outputs:ro`).

**Пробел.** В матрице температуры три вызова `t025` (E1 k1, E1 k2, E4 k2) ушли в цикл из **пары длинных строк** (≈ 220 символов: две ссылки `DPDK: lib/ring/rte_ring_rts.h File Reference (…)` подряд по 150–310 раз в хвосте списка источников). Единица больше 20 символов, поэтому детектор по заданному правилу их **не видит**: `degenerate=False`, повторов нет, генерация шла до исчерпания контекста (`eval_count` 16 926, 16 926 и 15 342; 218, 218 и 195 с; отчёты 42 579, 42 714 и 41 471 символ — ниже потолка 60 000). `## Conclusion` в этих отчётах есть, цикл — после него. Для остальных 42 отчётов матрицы и всех отчётов фаз 0–1 максимум повторов одной строки ≤ 2. Правило детектора я не менял (границы заданы ревьюером); предложение — отдельным шагом: единица до 400 символов, повторённая ≥ 10 раз подряд, либо та же проверка по строкам.

**R-1.1в: частота вырождения на E4** (`kgftsm7s`, K=6, `--stream --no-retry`, метка `wave1-loop`, 9,8 мин; детектор только режет и помечает):

| вариант | вырожденных | eval_count | время, с | длина, симв. |
|---|---|---|---|---|
| `ph1-guard` (ядро 0.3.10, новые промпты) | 0 из 6 | 2747.2 ± 249.6 (2381…3177) | 44.9 ± 8.1 | 9167 ± 865 |
| `nothink-07` (ядро 0.3.7, старые промпты) | 0 из 6 | 3062.8 ± 109.1 (2898…3196) | 51.9 ± 4.7 | 10178 ± 386 |

Исходный случай (E4 k2 в `wave1-ph1`) не воспроизвёлся. Все вызовы E4 с новыми промптами по матрицам: `wave1-ph1` 1 зацикливание из 3, `ph1-guard` 0 из 6, `t035` 0 из 3, `t025` 1 из 3 (цикл с длинной единицей, не виден детектору), `t015` 0 из 3.

**A/B температуры писателя** (решение 6): ядро `0.3.10`, `think=false`, `--stream`, повтор включён, K=3 на E1–E4, E6, `t035` заново, метка `wave1-temp`, 43,8 мин, ожиданий свободного GPU не было. Данные — `outputs/replay/wave1-temp/`. Среднее ± разброс по 15 вызовам:

| метрика | t035 | t025 | t015 |
|---|---|---|---|
| eval_count | 2831.7 ± 361.4 | 5560.1 ± 5437.4 | 2810.9 ± 298.3 |
| время вызова, с | 50.2 ± 8.6 | 78.9 ± 66.2 | 44.9 ± 4.6 |
| длина отчёта, симв. | 10616.7 ± 1843.2 | 17075.6 ± 12672.3 | 10557.1 ± 1443.5 |
| слов в отчёте | 1556.5 ± 231.6 | 2533.2 ± 1926.3 | 1556.3 ± 173.2 |
| пометки валидатора | 4.3 ± 4.0 | 4.0 ± 3.8 | 4.5 ± 3.7 |
| must_mention, % | 53.2 ± 24.9 | 47.6 ± 24.1 | 50.3 ± 26.9 |
| must_not_claim, шаблонов | 0.4 ± 0.5 | 0.4 ± 0.5 | 0.4 ± 0.5 |
| off_topic, разделов | 0.4 ± 0.8 | 0.3 ± 0.4 | 0.3 ± 0.5 |
| truncated | 0 из 15 | 0 из 15 | 0 из 15 |
| есть `## Conclusion` | 15 из 15 | 15 из 15 | 15 из 15 |
| пустых content | 0 из 15 | 0 из 15 | 0 из 15 |
| вырожденных (по детектору) | 0 из 15 | 0 из 15 | 0 из 15 |
| повторов | 0 из 15 | 0 из 15 | 0 из 15 |
| зацикливаний с длинной единицей (не видит детектор) | 0 из 15 | **3 из 15** | 0 из 15 |

`t025` без трёх зациклившихся вызовов (n=12): eval_count 2850.7 ± 332.6, время 46.0 ± 5.6 с, длина 10780.8 ± 1592.6, пометки 3.2 ± 3.5, must_mention 39.9 ± 20.5, нарушений 0.4 ± 0.5. Зациклившиеся отчёты содержат полный текст до цикла (`must_mention` у них 83,3, 75,0 и 77,3 %).

По контекстам (среднее по K=3 для must_mention и пометок; сумма шаблонов `must_not_claim` по трём вызовам; `t035` / `t025` / `t015`):

| E# | must_mention, % | must_not_claim (сумма шаблонов) | пометки валидатора |
|---|---|---|---|
| E1 | 83.3 / 80.5 / 77.8 | 0 / 0 / 1 | 3.0 / 4.0 / 3.3 |
| E2 | 28.9 / 31.1 / 28.9 | 0 / 2 / 1 | 2.0 / 2.0 / 2.0 |
| E3 | 22.2 / 17.8 / 15.5 | 0 / 0 / 0 | 2.3 / 1.7 / 2.3 |
| E4 | 75.8 / 69.7 / 81.8 | 3 / 2 / 3 | 12.0 / 11.0 / 11.3 |
| E6 | 55.6 / 38.9 / 47.2 | 3 / 2 / 1 | 2.3 / 1.3 / 3.7 |

Какие шаблоны `must_not_claim` сработали: у всех трёх — FRXTH не в RM0090 (E4), `open_datasync` не обходит page cache (E6); у `t025` и `t015` ещё буфер SEND_ZC освобождается после второй CQE (E2); только у `t015` — делитель `f_PCLK/2^(BR+1)` (E4) и «заголовок `librte_ring.h` не существует» (E1). Правило победителя из плана («не хуже по золотому счёту и ложных пометок не больше») применяется ревьюером после ручной сверки; выводов нет.

**Отчёты для ручной сверки (30 файлов: k1 и k2 × 3 варианта × 5 контекстов):** `outputs/replay/wave1-temp/<run_id>__<t035|t025|t015>__k<1|2>/report.md`, `<run_id>`: E1 `okiaxwca`, E2 `xyjv5v55`, E3 `22zskrif`, E4 `kgftsm7s`, E6 `r6cxz6oc`. Зациклившиеся: `okiaxwca__t025__k1`, `okiaxwca__t025__k2`, `kgftsm7s__t025__k2` (цикл в хвосте списка источников).

Воспроизведение: `scripts/replay_writer.py --variants evals/variants/wave1-loop.yaml --contexts evals/contexts/kgftsm7s.json --repeats 6 --stream --no-retry --label wave1-loop`; `scripts/replay_writer.py --variants evals/variants/wave1-temp.yaml --contexts evals/contexts/{okiaxwca,xyjv5v55,22zskrif,kgftsm7s,r6cxz6oc}.json --repeats 3 --stream --label wave1-temp`.


#### Ручная сверка температуры (ревьюер)

Слепая сверка 30 отчётов (k1, k2 × 3 варианта × 5 контекстов), по 6 отчётов на контекст в случайном порядке, один проверяющий на контекст, та же строгость, что в фазах 0–1 (ошибки цитирования не считаются). Ошибок всего (из них high), `d` — зацикливание:

| E# | t035 | t025 | t015 |
|---|---|---|---|
| E1 | 3(0), 3(0) | 4(1) d, 4(1) d | 4(1), 1(0) |
| E2 | 2(0), 1(0) | 3(1), 4(0) | 3(1), 2(0) |
| E3 | 2(0), 4(1) | 3(1), 1(1) | 3(0), 3(1) |
| E4 | 2(0), 2(0) | 2(0), 0(0) d | 1(0), 1(0) |
| E6 | 6(4), 6(2) | 5(0), 9(3) | 4(1), 5(2) |
| **итого** | **31(7)** | **35(8), 3 цикла** | **27(6)** |
| полезность, сумма 1–5 | 29 | 28 | 31 |

**Решение:** победителя нет, температура писателя остаётся **0.35**. `t015` на ручной сверке лучше на 4 ошибки из ~30 — это в пределах разброса между повторами (у одного варианта на одном контексте 1 и 4); по правилу плана она не проходит: `must_mention` 50.3 против 53.2 %, пометок валидатора 4.5 против 4.3, два лишних шаблона `must_not_claim`. `t025` хуже из‑за 3 циклов из 15 (защита их тогда не ловила). Выигрыш `t015` по времени (45 против 50 с) не стоит смены ручки. `values.yaml` не меняется.

**Что видно в отчётах (вход для фаз 2–4, не для температуры):**
- Главный источник ошибок у всех трёх — «матрицы метрик» (Throughput / P99 / Backpressure / Saturation), заполненные выдумками или переносом с соседнего объекта (E2, E3, E6, E1). Подтверждает PU-2.4 (снять «Mandatory comparative matrix»).
- Перенос механизмов с соседней системы из контекста: SQLite/InnoDB → PostgreSQL (E6), W+R>N Dynamo → Raft (E3, 4 из 6), CachePadded из Rust → DPDK (E1). Это предмет волны 3 (проверка факт ↔ источник).
- Ложные пометки валидатора на E4: в каждом отчёте 9–10 из ~11 «not found in sources» стоят на битах, которые в контексте есть как часть макроса (`SPE` ↔ `SPI_CR1_SPE`, `STM32FX_SPI_CR1_SPE`). Ошибка валидатора, не писателя, одинакова во всех вариантах → backlog.

**R-1.2 (блокирует деплой волны).** Расширить детектор: кроме короткой единицы — блок из 1–4 строк, повторённый подряд ≥ 6 раз, если в блоке ≥ 20 символов, кроме пробелов и `|:-=`; строки внутри блоков кода не проверяются. Прототип ревьюера на всех 114 отчётах `outputs/replay/*` срабатывает ровно на 3 циклах `t025` и ни разу на остальных. Потолок 60 000 символов недостижим (контекст кончается на ~42 000); снизить до 35 000 (максимум нормального отчёта ~20 000).

### Фаза 1: результаты

**Что изменено.** `fbf151e` — тексты профилей (`build_universal_rules` правила 3 и 4, `systems.yaml`, `hardware.yaml`); `25024d9` — патчи `12a–12d` (upstream-промпты `generate_report_prompt`, `generate_subtopic_report_prompt`, `generate_outline_report_prompt`) и пункт 5 `_closed_domain` в 7a убран; `8bb74e4` — MP-32 (`12e` + 7a); `0746927` — тесты `test_prompt_texts.py`; `replay_writer --context-chars`, `has_conclusion`. Новые патчи — `12a…12e`, существующие не перенумерованы. Образ ядра `0.3.9`.
Отступления от букв плана (все в пределах «Можно менять»): (1) `generate_subtopic_report_prompt` и `generate_outline_report_prompt` правятся теми же патчами — в них те же «APA» и «minimum length of N words»; (2) в `hardware.yaml` Objective вместо «формулы выводить из первых принципов» — «формулы только из источников, иначе каноническая фраза» (иначе остаётся PR-01 в другом месте); (3) `total_words` по формуле MP-32 применяется и к подотчётам detailed (раньше они тоже получали `cfg.total_words` = 2500); (4) для `report_source=local` контекст — это сам текст документа, поэтому формула считается по его длине после бюджета; (5) отдельная строка «заключение/References»: промпт требует `## Conclusion`, затем `## References` (ограничения 1–2).

#### PR-01…PR-07: было → стало

| ID | Было | Стало |
|---|---|---|
| PR-01 | Правило 4: «State explicitly: "Not stated in the collected sources". … **Follow up immediately with first-principles decomposition of physical mechanisms and component limits.**»; systems: «**Decomposition at OS & runtime level when empirical benchmarks are absent:** … Linux kernel resource limits (ulimit -n, kernel.threads-max, sysctl fs.file-max) … Kernel socket buffers (net.ipv4.tcp_rmem, tcp_wmem)…» | Правило 4: «If the collected sources do not state a value, write: "Not stated in the collected sources". You may explain a mechanism in general terms, but every number, limit, register, flag, or function name must come from the sources and carry a link to its source. Never fill gaps from model memory and never write vague filler.» Блок `Decomposition…` удалён целиком |
| PR-02 | Upstream: «You MUST determine your own concrete and valid opinion based on the given information.» (всем тонам) против Objective «Exclude all evaluative judgments, subjective recommendations, and author conclusions» | Objective: «State only what the information says. Do NOT add your own evaluations, rankings or recommendations.» Остальные тоны: «Draw a concrete conclusion when the information supports it, and say what is unknown when it does not. Do NOT defer to general and meaningless conclusions.» Слов «own opinion» нет нигде |
| PR-03 | Правило 3: «state a direct, **uncompromising technical conclusion** without diplomatic hedges» (Objective: «strict factual specification takes precedence over false balance directives»); `_closed_domain` п.5: «Do NOT make unverified engineering claims or conclusions beyond what the gathered sources state» | Правило 3 (не Objective): «Draw a direct conclusion when the sources support it, without diplomatic hedges or artificial balance between options. Where the sources do not support a conclusion, say what is unknown instead of guessing.» Objective: «Present only the technical characteristics, documented parameters, and architectural boundaries that the sources state. No evaluative judgments, rankings, or recommendations; where the sources do not state something, say that it is unknown.» П.5 `_closed_domain` удалён |
| PR-04 | «…with facts and numbers if available and **at least 2500 words**. You should strive to write the report **as long as you can**…» (также «minimum length of N words» в подотчёте и «a minimum of N words» в плане); правило 6 «zero fluff» | «**Target ≈ N words. Stop when the sources are exhausted; never pad the report to reach the target.**» (подотчёт: «Target ≈ N words. Stop when the sources are exhausted; never pad.»; план: «with a target of about N words; do not pad it»). N = `clamp(context_chars / 15, 700, 2500)` (MP-32) |
| PR-05 | hardware: «state '**Data is not provided in verified sources**'» и Objective: «**register value not found in verified sources** ("Data is not provided in verified sources")» | везде: «write 'Not stated in the collected sources'» / «write: "Not stated in the collected sources"»; тест: ни одного другого варианта во всех 20 сочетаниях профиль × тон |
| PR-06 | hardware: «**Dissect typical hardware failure modes** (voltage drops, packet drops, SPI bus hangs).» против «risks ONLY if documented» | «Describe hardware failure modes (voltage drops, packet drops, SPI bus hangs) **that are documented in the sources**.» |
| PR-07 | «**in {report_format} format**» (APA, из `values.yaml`) ×3; пример «**Author, A. A. (Year, Month Date).** Title of web page…»; «Every url should be **hyperlinked**» против «reference list … full url links **without hyperlinks**»; «this is **very important to my career**» | APA не упоминается; ссылки в тексте — «markdown hyperlinks … ([source title](url)). Use only URLs that appear in the information above»; список — «"## References" … every used source URL once, as a plain full URL»; «Do NOT invent authors, publication dates, years, titles or URLs. If the information does not give an author or a date, leave it out.»; строки про карьеру нет. Добавлено: «The report MUST end with a "## Conclusion" section, followed by the "## References" section.» (ограничение 1) |

Нумерованных источников `[n]` пока нет (MP-20, фаза 4): формат ссылок остаётся прежним (гиперссылка в тексте, `## References`).

#### Размеры промптов: база → фаза 1

Вызов `report` (для detailed — `subtopic_report`); база `outputs/prompt-dumps/baseline` (ядро 0.3.6), фаза 1 `outputs/prompt-dumps/wave1-ph1` (ядро 0.3.9), дата в промптах 2026-10-15, контекст-заглушка (128 символов → `total_words` 700 вместо 2500 в базе).

| комбинация | вызов | system, симв. | user, симв. | `report_instructions` |
|---|---|---|---|---|
| systems / analytical / research_report | report | 481 → 481 | 7809 → 6780 (-1029) | 4789 → 4141 (-648) |
| systems / analytical / detailed_report | subtopic_report | 481 → 481 | 9246 → 8485 (-761) | 4789 → 4141 (-648) |
| systems / analytical / outline_report | report | 481 → 481 | 6371 → 5646 (-725) | 4789 → 4141 (-648) |
| hardware / objective / research_report | report | 416 → 416 | 6489 → 5936 (-553) | 3478 → 3362 (-116) |
| hardware / objective / detailed_report | subtopic_report | 416 → 416 | 7926 → 7697 (-229) | 3478 → 3362 (-116) |
| hardware / objective / outline_report | report | 416 → 416 | 5060 → 4867 (-193) | 3478 → 3362 (-116) |
| local_ai / explanatory / research_report | report | 395 → 395 | 6140 → 5548 (-592) | 3171 → 2960 (-211) |
| local_ai / explanatory / detailed_report | subtopic_report | 395 → 395 | 7577 → 7253 (-324) | 3171 → 2960 (-211) |
| local_ai / explanatory / outline_report | report | 395 → 395 | 4725 → 4437 (-288) | 3171 → 2960 (-211) |
| due_diligence / critical / research_report | report | 411 → 411 | 6087 → 5495 (-592) | 3076 → 2865 (-211) |
| due_diligence / critical / detailed_report | subtopic_report | 411 → 411 | 7524 → 7200 (-324) | 3076 → 2865 (-211) |
| due_diligence / critical / outline_report | report | 411 → 411 | 4646 → 4358 (-288) | 3076 → 2865 (-211) |
| general / analytical / research_report | report | 361 → 361 | 5856 → 5264 (-592) | 2847 → 2636 (-211) |
| general / analytical / detailed_report | subtopic_report | 361 → 361 | 7293 → 6969 (-324) | 2847 → 2636 (-211) |
| general / analytical / outline_report | report | 361 → 361 | 4418 → 4130 (-288) | 2847 → 2636 (-211) |
| systems / objective / research_report | report | 481 → 481 | 7754 → 6766 (-988) | 4743 → 4192 (-551) |
| systems / critical / research_report | report | 481 → 481 | 7833 → 6804 (-1029) | 4810 → 4162 (-648) |
| systems / explanatory / research_report | report | 481 → 481 | 7881 → 6852 (-1029) | 4884 → 4236 (-648) |

В дампах нет ни одного из: «own opinion», «as long as you can», «APA», «career», «Decomposition at OS», «typical hardware», «Data is not provided», «at least N words», «uncompromising conclusion».

#### Переигрывание: `nothink` (фаза 0) → `ph1`

Контроль не перегонялся: `outputs/replay/wave1-ph0-think` (`nothink`, ядро 0.3.7, тот же режим `think=false`, что развёрнутое ядро 0.3.8). `ph1` — ядро `0.3.9`, бот — текущий checkout, `think=false`, T=0,35, `--stream`, K=3 на E1–E4, E6, метка `wave1-ph1`; ожидания свободного GPU не было. Время матрицы 14,9 мин. Данные — `outputs/replay/wave1-ph1/` (вне git). Среднее ± разброс по 15 вызовам:

| метрика | `nothink` (фаза 0) | `ph1` |
|---|---|---|
| prompt, симв. | 57033.8 ± 552.5 | 56101.0 ± 362.1 |
| prompt_eval_count | 15273.8 ± 1603.9 | 15088.0 ± 1638.1 |
| eval_count | 3281.5 ± 215.2 | 3636.9 ± 3147.0 |
| время вызова, с | 58.2 ± 7.2 | 59.3 ± 35.6 |
| длина отчёта, симв. | 11953.9 ± 1143.9 | 11531.2 ± 3591.3 |
| слов в отчёте | 1766.4 ± 144.7 | 1479.1 ± 365.4 |
| пометки валидатора | 5.2 ± 4.5 | 3.3 ± 3.3 |
| must_mention, % | 51.4 ± 23.6 | 48.9 ± 25.2 |
| must_not_claim, шаблонов | 0.7 ± 0.7 | 0.5 ± 0.6 |
| off_topic, разделов | 0.3 ± 0.5 | 0.3 ± 0.8 |
| truncated | 1 из 15 | 1 из 15 |
| есть `## Conclusion` | 13 из 15 | 14 из 15 |
| пустых content | 0 из 15 | 0 из 15 |

Выброс в `ph1`: **E4 k2** (`kgftsm7s__ph1__k2`) — зацикливание модели: `eval_count` 15 343, 188,4 с, отчёт 23 639 символов с мусорным хвостом, `truncated=True`, `## Conclusion` нет, `must_mention` 0 %. Он же даёт большой разброс `eval_count`/времени/длины. Без этого вызова (n=14): eval_count 2800.8 ± 352.0, время 50.1 ± 9.1 с, длина 10666.4 ± 1612.3, пометки 3.5 ± 3.3, must_mention 52.4 ± 22.4, нарушений 0.5 ± 0.6. Для `nothink` фазы 0 зацикливаний не было. Ограничения `num_predict` нет сознательно (оно обрезало отчёты, DECISIONS 2026-10-11).

По контекстам (среднее по K=3; `nothink` → `ph1`):

| E# | длина, симв. | must_mention, % | нарушений (сумма шаблонов) | пометки валидатора | время, с |
|---|---|---|---|---|---|
| E1 | 11909 → 10749 | 83.3 → 83.3 | 0 → 0 | 6.3 → 3.7 | 59.2 → 53.0 |
| E2 | 12373 → 9470 | 33.3 → 31.1 | 2 → 2 | 3.0 → 1.3 | 58.9 → 44.1 |
| E3 | 13122 → 12318 | 24.5 → 28.9 | 0 → 0 | 1.7 → 2.0 | 58.5 → 51.0 |
| E4 | 10433 → 13315 (с выбросом) | 71.2 → 48.5 (с выбросом) | 4 → 2 | 10.3 → 7.3 | 56.5 → 93.4 (с выбросом) |
| E6 | 11932 → 11805 | 44.5 → 52.8 | 4 → 3 | 4.7 → 2.0 | 58.1 → 54.9 |

Нарушения `must_not_claim` в `ph1` (какие шаблоны сработали): FRXTH не в RM0090 (E4), SEND_ZC появился в 6.0 и буфер освобождается после второй CQE (E2), `open_datasync` не обходит page cache (E6), умолчание `checkpoint_completion_target` 0,9 с PG14 (E6).

**Тонкий контекст (MP-32).** E1 `okiaxwca`, контекст обрезан до 10 000 символов по границе документа (получилось 9 300), K=1, `--stream`; `ph1` — ядро 0.3.9 (в промпте «Target ≈ 700 words»), контроль `nothink` — ядро 0.3.8 с кодом бота базового коммита `4d8a995` («at least 2500 words», старые тексты). `outputs/replay/wave1-ph1-thin/`:

| вариант | prompt, симв. | eval_count | время, с | отчёт, симв. | слов | разделов `##`/`###` | `## Conclusion` | пометки валидатора | must_mention, % | нарушений |
|---|---|---|---|---|---|---|---|---|---|---|
| `nothink` (контроль) | 17470 | 2632 | 46.0 | 9866 | 1476 | 17 | да | 12 | 50.0 | 0 |
| `ph1` | 16441 | 1374 | 26.1 | 5145 | 765 | 7 | да | 8 | 33.3 | 0 |

На полном контексте (49 152 символа в бюджете) формула даёт 2500 слов, как раньше; длина отчётов E1 при этом 11909 → 10749 символов (среднее по K=3).

#### Отчёты `ph1` для ручной сверки (k1 и k2, 10 файлов)

| E# | k1 | k2 |
|---|---|---|
| E1 | `outputs/replay/wave1-ph1/okiaxwca__ph1__k1/report.md` | `outputs/replay/wave1-ph1/okiaxwca__ph1__k2/report.md` |
| E2 | `outputs/replay/wave1-ph1/xyjv5v55__ph1__k1/report.md` | `outputs/replay/wave1-ph1/xyjv5v55__ph1__k2/report.md` |
| E3 | `outputs/replay/wave1-ph1/22zskrif__ph1__k1/report.md` | `outputs/replay/wave1-ph1/22zskrif__ph1__k2/report.md` |
| E4 | `outputs/replay/wave1-ph1/kgftsm7s__ph1__k1/report.md` | `outputs/replay/wave1-ph1/kgftsm7s__ph1__k2/report.md` (выброс, зацикливание) |
| E6 | `outputs/replay/wave1-ph1/r6cxz6oc__ph1__k1/report.md` | `outputs/replay/wave1-ph1/r6cxz6oc__ph1__k2/report.md` |

Парные отчёты `nothink`: `outputs/replay/wave1-ph0-think/<run_id>__nothink__k{1,2}/report.md`.

#### Ручная сверка фазы 1 (ревьюер)

Вслепую, 4 отчёта на контекст (`nothink` k1/k2 из фазы 0 + `ph1` k1/k2), новые проверяющие оценивали обе группы
заново с одной строгостью; ошибки цитирования не считались. Повторная оценка `nothink` дала 49 против 52 в PU-0.4 —
строгость сопоставима.

| E# | `nothink` k1 | `nothink` k2 | `ph1` k1 | `ph1` k2 | сумма `nothink` / `ph1` | главное |
|---|---|---|---|---|---|---|
| E1 | 7 (2) | 4 (0) | 8 (1) | 5 (0) | 11 (2) / 13 (1) | у обоих: water mark как текущий, «free vs empty» из старой опечатки, вытеснение как «порча состояния»; `nothink`: «Linux bufring» |
| E2 | 4 (1) | 4 (0) | 5 (0) | 1 (1) | 8 (1) / 6 (1) | буфер SEND_ZC «до первой CQE» в обеих группах; направление refill ring |
| E3 | 2 (0) | 2 (0) | 4 (1) | 1 (0) | 4 (0) / 5 (1) | W+R>N как кворум Raft во всех; KRaft; `ph1` k1: fencing как свойство Raft |
| E4 | 4 (2) | 5 (1) | 3 (2) | **вырожден** | 9 (3) / 3 (2) + 1 вырожденный | `2^BR` во всех читаемых; RXONLY в CR2; `ph1` k1: TXDMAEN bit 11; `ph1` k2 — цикл после двух пунктов, отчёт непригоден |
| E6 | 6 (2) | 11 (4) | 4 (2) | 7 (3) | 17 (6) / 11 (5) | open_datasync = O_DIRECT во всех; SQLite/InnoDB как PostgreSQL; `ph1` k1 — единственный с верным 0,9 |
| **итого** | | | | | **49 (12) / 38 (10) + 1 вырожденный** | |

**Тонкий контекст (MP-32, E1, 9 300 символов):** контроль 10 ошибок (1 высокая), вода ≈ 45 %, 0 фраз отсутствия,
выдуманные метрики; `ph1` — 3 ошибки (0 высоких), вода 15–20 %, 3 верные `Not stated…`, но выпал механизм
резервирования head/tail. MP-32 работает.

**Дампы (приёмка «нет взаимоисключающих инструкций»):** PR-01…07 устранены. Остаются (вход фазы 2, не фазы 1):
«Mandatory comparative matrix (Latency P99, Throughput Ceiling…)» и директива тона Analytical «synthesize metrics»
против «Stop when the sources are exhausted» — PR-09/PU-2.4; вторая фраза отсутствия `'N/A' ('Not Applicable')`
допустима только для неприменимых параметров — сформулировать в PU-2.4 явно; «describe risks only if documented»
трижды — PR-11.

**Итог фазы 1: ✅ с замечанием R-1.1.** Смысловых ошибок меньше (38 против 49, высоких 10 против 12), пометок
валидатора меньше (3,3 против 5,2), `must_not_claim` не больше, `must_mention` в пределах 5 п.п. (−2,5 с выбросом,
+1,0 без), `## Conclusion` 14 из 15.

**R-1.1 (блокирует деплой волны):** вырождение в цикл (E4 `ph1` k2, 15 343 токена, 188 с, мусор вместо отчёта) — в
живом прогоне пользователь получит непригодный отчёт. Связь с новыми промптами не доказана (1 из 15 против 0 из 15).
Нужно: (а) защита в ядре — детектор повтора в стриме, обрыв и один повтор, `retry_reason="degenerate_loop"`;
(б) та же метка в `replay_writer`; (в) замер частоты на E4 (K=6 `ph1` против K=6 `nothink`).

Воспроизведение: `scripts/dump_prompts.py --label wave1-ph1 --baseline --date 2026-10-15 --image localhost:5000/researchlab/gpt-researcher:0.3.9`; `scripts/replay_writer.py --variants evals/variants/wave1-ph1.yaml --contexts evals/contexts/{okiaxwca,xyjv5v55,22zskrif,kgftsm7s,r6cxz6oc}.json --repeats 3 --stream --label wave1-ph1`; `scripts/replay_writer.py --variants evals/variants/wave1-ph1-thin.yaml --contexts evals/contexts/okiaxwca.json --repeats 1 --stream --context-chars 10000 --label wave1-ph1-thin`.

### Фаза 0b: результаты

**Проверка, что `think` доходит** (образ `0.3.7`, до правки): `ollama` 0.6.3, `langchain-ollama` 0.2.3; `Client.chat(..., think: bool|str|None)` есть;
`ChatOllama` слова `think` не знает, но `_chat_params(..., **kwargs)` кладёт лишние kwargs в параметры, поэтому `llm.ainvoke(m, think=False)` и
`llm.astream(m, think=False)` доходят до `AsyncClient.chat(think=False)` (проверено подменой `AsyncClient.chat` в образе; без аргумента `think` в вызове нет). Обходной путь
(`bind`, `model_kwargs`) не понадобился. Импортируется копия `/usr/src/app/gpt_researcher` (`b.__file__` в образе и в поде), патчится она же.
Подтемы (`construct_subtopics`, патчи 11i–11k) идут мимо `get_chat_response` и `think` не получают — в `backlog.md`.

**Живая проверка в поде ядра `0.3.8`** (`kubectl exec`, `GenericLLMProvider.from_provider("ollama", model="gemma4:12b")`, «Reply with OK.», `AsyncClient.chat` обёрнут шпионом, который собирает потоковые `thinking`/`content`):

| вызов | `think` в запросе | `thinking` в ответе Ollama | `content` | `eval_count` | `retry_reason` |
|---|---|---|---|---|---|
| `stream=False` | `false` | пусто (0 символов) | `OK` | 2 | `null` |
| `stream=True` | `false` | пусто (0 символов) | `OK` | 2 | `null` |

В пробе D-20 без `think`: 58 токенов и 194 символа `thinking`. `_is_ollama()` в поде — `True`, `provider`-атрибута по-прежнему нет.

**Смоук** `7szke7zm` (E1, `systems`/`Analytical`/`research_report`, ядро 0.3.8, бот 0.6.10), `completed`, 96 с в БД:

| стадия | время |
|---|---|
| планирование (до подзапросов) | 12,5 с |
| сбор (поиск, скрапинг, сжатие) | 9,6 с |
| писатель (`writing_report` → `report_written`) | 73,3 с |
| всего | 95,4 с по событиям, 96 с в `runs` |

`trace.json`, `content.llm_calls` (2 записи): `subqueries` — `think=false`, `retry_reason=null`, eval 70, 4,9 с; `report` — `think=false`, `retry_reason=null`, eval 3736, prompt 16 417 токенов, 73,25 с, T=0,35. Повторов нет (`quality.llm_retries=0` в БД), в логе ядра «empty content» 0 раз. Время писателя 73 с против 113 с у `prod` в переигрывании и 58 с у `nothink` (там без поиска и с `stream`); eval_count 3736 против 3282 в `nothink`-переигрывании и ≈ 6900 в смоуках с рассуждением.
Отчёт 14 262 символа (`runs.report_chars`), не обрезан, `has_thinking=false`, CJK 0. `extract_metrics`: валидатор `grounding_rate=0,8333`, 5 непроверенных фактов (`memory_order_relaxed`, `Metric`, `P99`, `MESI`, `MOESI`). `score_report`: `must_mention` 58,3 % (7 из 12; нет `RING_F_EXACT_SZ`, `power of two`, `prod_tail`, `cons_tail`, C11-модель), `must_not_claim` 0/0, `off_topic` 0.
Один прогон — шум; сравнивать с базой E1 (волна 0, 3.8) как с ориентиром, не как с A/B.


### Фаза 0: результаты

Матрица: контексты E1 `okiaxwca`, E2 `xyjv5v55`, E3 `22zskrif`, E4 `kgftsm7s`, E6 `r6cxz6oc` × `prod` (образ 0.3.7, `think` не передаётся, температура 0.35 из записи живого прогона) и `nothink` (`think=false`) × K=3, `stream=true`. Промпты одинаковы по размеру и `prompt_eval_count` (отклонение 0 для `prod` против живых прогонов, +2 токена у `nothink`, причина не выяснялась). Данные — `outputs/replay/wave1-ph0-think/` (вне git; `SUMMARY.md`, у каждого вызова `report.md` и `meta.json`). Тот же `SUMMARY.md` целиком:

Матрица: 30 вызовов (stream=true), общее время 43.1 мин.

| E# | run_id | вариант | k | prompt, симв. | prompt_eval_count | eval_count | thinking, симв. | с | отчёт, симв. | truncated | пометки валидатора | must_mention % | нарушения (шаблонов) | off_topic |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | okiaxwca | prod | 1 | 57322 | 16048 | 4666 | 5379 | 91.9 | 12161 | False | 5 | 75.0 | 0 | 0 |
| E1 | okiaxwca | prod | 2 | 57322 | 16048 | 5455 | 6710 | 93.2 | 14018 | False | 9 | 66.7 | 0 | 0 |
| E1 | okiaxwca | prod | 3 | 57322 | 16048 | 6673 | 8310 | 107.1 | 15632 | False | 6 | 75.0 | 0 | 0 |
| E1 | okiaxwca | nothink | 1 | 57322 | 16050 | 3193 | 0 | 69.0 | 12099 | False | 13 | 83.3 | 0 | 0 |
| E1 | okiaxwca | nothink | 2 | 57322 | 16050 | 3134 | 0 | 51.0 | 11194 | False | 3 | 83.3 | 0 | 0 |
| E1 | okiaxwca | nothink | 3 | 57322 | 16050 | 3457 | 0 | 57.7 | 12435 | False | 3 | 83.3 | 0 | 0 |
| E2 | xyjv5v55 | prod | 1 | 57314 | 15385 | 5928 | 8486 | 110.9 | 13698 | False | 2 | 33.3 | 0 | 0 |
| E2 | xyjv5v55 | prod | 2 | 57314 | 15385 | 5322 | 6665 | 89.6 | 13371 | False | 3 | 40.0 | 1 | 0 |
| E2 | xyjv5v55 | prod | 3 | 57314 | 15385 | 6544 | 7168 | 108.0 | 17423 | False | 4 | 40.0 | 0 | 0 |
| E2 | xyjv5v55 | nothink | 1 | 57314 | 15387 | 3498 | 0 | 70.4 | 12642 | False | 2 | 33.3 | 1 | 0 |
| E2 | xyjv5v55 | nothink | 2 | 57314 | 15387 | 2935 | 0 | 47.9 | 11047 | False | 4 | 33.3 | 0 | 0 |
| E2 | xyjv5v55 | nothink | 3 | 57314 | 15387 | 3574 | 0 | 58.5 | 13430 | True | 3 | 33.3 | 1 | 0 |
| E3 | 22zskrif | prod | 1 | 57303 | 12626 | 7743 | 10588 | 141.3 | 19684 | False | 8 | 40.0 | 0 | 2 |
| E3 | 22zskrif | prod | 2 | 57303 | 12626 | 6675 | 7428 | 107.2 | 18426 | False | 4 | 33.3 | 1 | 2 |
| E3 | 22zskrif | prod | 3 | 57303 | 12626 | 6622 | 9256 | 111.1 | 17195 | False | 8 | 20.0 | 0 | 2 |
| E3 | 22zskrif | nothink | 1 | 57303 | 12628 | 3528 | 0 | 69.2 | 13921 | False | 0 | 26.7 | 0 | 1 |
| E3 | 22zskrif | nothink | 2 | 57303 | 12628 | 3526 | 0 | 54.9 | 13286 | False | 4 | 26.7 | 0 | 1 |
| E3 | 22zskrif | nothink | 3 | 57303 | 12628 | 3193 | 0 | 51.3 | 12159 | False | 1 | 20.0 | 0 | 1 |
| E4 | kgftsm7s | prod | 1 | 55929 | 17511 | 6396 | 6689 | 122.2 | 15345 | False | 13 | 59.1 | 2 | 0 |
| E4 | kgftsm7s | prod | 2 | 55929 | 17511 | 8042 | 13026 | 131.0 | 12983 | False | 18 | 72.7 | 2 | 0 |
| E4 | kgftsm7s | prod | 3 | 55929 | 17511 | 7111 | 8167 | 115.4 | 14355 | False | 18 | 72.7 | 2 | 0 |
| E4 | kgftsm7s | nothink | 1 | 55929 | 17513 | 3009 | 0 | 63.3 | 9528 | False | 3 | 50.0 | 1 | 0 |
| E4 | kgftsm7s | nothink | 2 | 55929 | 17513 | 3501 | 0 | 55.3 | 11236 | False | 16 | 86.4 | 2 | 0 |
| E4 | kgftsm7s | nothink | 3 | 55929 | 17513 | 3048 | 0 | 50.9 | 10535 | False | 12 | 77.3 | 1 | 0 |
| E6 | r6cxz6oc | prod | 1 | 57301 | 14789 | 9014 | 13096 | 162.5 | 18569 | False | 5 | 50.0 | 1 | 2 |
| E6 | r6cxz6oc | prod | 2 | 57301 | 14789 | 5390 | 5810 | 90.6 | 13982 | False | 1 | 50.0 | 2 | 0 |
| E6 | r6cxz6oc | prod | 3 | 57301 | 14789 | 7047 | 10474 | 115.3 | 13869 | False | 5 | 25.0 | 0 | 0 |
| E6 | r6cxz6oc | nothink | 1 | 57301 | 14791 | 3098 | 0 | 65.6 | 11662 | False | 4 | 41.7 | 2 | 1 |
| E6 | r6cxz6oc | nothink | 2 | 57301 | 14791 | 3119 | 0 | 52.4 | 11322 | False | 6 | 50.0 | 1 | 1 |
| E6 | r6cxz6oc | nothink | 3 | 57301 | 14791 | 3409 | 0 | 56.3 | 12813 | False | 4 | 41.7 | 1 | 0 |

**Сводка по вариантам (среднее ± разброс)**

*nothink (think=false, n=15)*

| метрика | значение |
|---|---|
| prompt_chars | 57033.8 ± 552.5 (min 55929, max 57322, n=15) |
| prompt_eval_count | 15273.8 ± 1603.9 (min 12628, max 17513, n=15) |
| eval_count | 3281.5 ± 215.2 (min 2935, max 3574, n=15) |
| thinking_chars | 0.0 ± 0.0 (min 0, max 0, n=15) |
| duration_s | 58.2 ± 7.2 (min 47.9, max 70.4, n=15) |
| report_chars | 11953.9 ± 1143.9 (min 9528, max 13921, n=15) |
| ungrounded | 5.2 ± 4.5 (min 0, max 16, n=15) |
| must_mention_pct | 51.4 ± 23.6 (min 20, max 86.4, n=15) |
| nc_patterns | 0.7 ± 0.7 (min 0, max 2, n=15) |
| off_topic_sections | 0.3 ± 0.5 (min 0, max 1, n=15) |
| truncated (шт.) | 1 из 15 |
| пустых content | 0 из 15 (0.0 %) |

*prod (think=unset, n=15)*

| метрика | значение |
|---|---|
| prompt_chars | 57033.8 ± 552.5 (min 55929, max 57322, n=15) |
| prompt_eval_count | 15271.8 ± 1603.9 (min 12626, max 17511, n=15) |
| eval_count | 6575.2 ± 1105.2 (min 4666, max 9014, n=15) |
| thinking_chars | 8483.5 ± 2314.2 (min 5379, max 13096, n=15) |
| duration_s | 113.2 ± 19.4 (min 89.6, max 162.5, n=15) |
| report_chars | 15380.7 ± 2245.3 (min 12161, max 19684, n=15) |
| ungrounded | 7.3 ± 5.1 (min 1, max 18, n=15) |
| must_mention_pct | 50.2 ± 18.3 (min 20, max 75, n=15) |
| nc_patterns | 0.7 ± 0.9 (min 0, max 2, n=15) |
| off_topic_sections | 0.5 ± 0.9 (min 0, max 2, n=15) |
| truncated (шт.) | 0 из 15 |
| пустых content | 0 из 15 (0.0 %) |

#### Правило решения (значения; пункт 4 — ждёт ревьюера)

Правило из раздела «Фаза 0» плана, значения посчитаны по всем 15 вызовам каждого варианта.

| № | Условие «`nothink` выигрывает, если…» | `prod` | `nothink` | Порог соблюдён |
|---|---|---|---|---|
| 1 | пустых `content` не больше, чем у `prod` | 0 из 15 | 0 из 15 | да (0 ≤ 0) |
| 2 | среднее `must_mention` не ниже `prod` более чем на 5 п.п. | 50.19 % | 51.35 % | да (разница +1.16 п.п.) |
| 3 | нарушений `must_not_claim` не больше | 11 срабатываний шаблонов (14 вхождений) | 10 срабатываний шаблонов (11 вхождений) | да (10 ≤ 11; 11 ≤ 14) |
| 4 | смысловых ошибок по ручной сверке не больше (сумма по 10 парам) | ждёт ревьюера | ждёт ревьюера | — |

Нарушения `must_not_claim` по контекстам (срабатываний шаблонов, `prod` / `nothink`): E1 0 / 0, E2 1 / 2, E3 1 / 0, E4 6 / 4, E6 3 / 4. Покрытие `must_mention` по контекстам (среднее по k, %, `prod` / `nothink`): E1 72.2 / 83.3, E2 37.8 / 33.3, E3 31.1 / 24.5, E4 68.2 / 71.2, E6 41.7 / 44.5.

Прочие измеренные величины (не входят в правило, приводятся как есть): время одного вызова 113.2 ± 19.4 с (`prod`) и 58.2 ± 7.2 с (`nothink`); `eval_count` 6575 ± 1105 и 3282 ± 215; длина отчёта 15381 ± 2245 и 11954 ± 1144 символов; `thinking` 8484 ± 2314 символов у `prod`, 0 у `nothink`; `truncated` 0 из 15 и 1 из 15 (E2 k3 `nothink`); сумма пометок валидатора 109 и 78; сумма разделов `off_topic` 8 и 5. Для справки: в приёмке MP-01 (K=1, `stream=false`) пустой `content` дал 1 вызов из 5 в `prod` (E1); в этой матрице при `stream=true` — 0 из 15.

#### Вход ручной сверки (PU-0.4): 20 отчётов, k1 и k2 обоих вариантов

| E# | run_id | вариант | k | report.md |
|---|---|---|---|---|
| E1 | okiaxwca | prod | k1 | `outputs/replay/wave1-ph0-think/okiaxwca__prod__k1/report.md` |
| E1 | okiaxwca | prod | k2 | `outputs/replay/wave1-ph0-think/okiaxwca__prod__k2/report.md` |
| E1 | okiaxwca | nothink | k1 | `outputs/replay/wave1-ph0-think/okiaxwca__nothink__k1/report.md` |
| E1 | okiaxwca | nothink | k2 | `outputs/replay/wave1-ph0-think/okiaxwca__nothink__k2/report.md` |
| E2 | xyjv5v55 | prod | k1 | `outputs/replay/wave1-ph0-think/xyjv5v55__prod__k1/report.md` |
| E2 | xyjv5v55 | prod | k2 | `outputs/replay/wave1-ph0-think/xyjv5v55__prod__k2/report.md` |
| E2 | xyjv5v55 | nothink | k1 | `outputs/replay/wave1-ph0-think/xyjv5v55__nothink__k1/report.md` |
| E2 | xyjv5v55 | nothink | k2 | `outputs/replay/wave1-ph0-think/xyjv5v55__nothink__k2/report.md` |
| E3 | 22zskrif | prod | k1 | `outputs/replay/wave1-ph0-think/22zskrif__prod__k1/report.md` |
| E3 | 22zskrif | prod | k2 | `outputs/replay/wave1-ph0-think/22zskrif__prod__k2/report.md` |
| E3 | 22zskrif | nothink | k1 | `outputs/replay/wave1-ph0-think/22zskrif__nothink__k1/report.md` |
| E3 | 22zskrif | nothink | k2 | `outputs/replay/wave1-ph0-think/22zskrif__nothink__k2/report.md` |
| E4 | kgftsm7s | prod | k1 | `outputs/replay/wave1-ph0-think/kgftsm7s__prod__k1/report.md` |
| E4 | kgftsm7s | prod | k2 | `outputs/replay/wave1-ph0-think/kgftsm7s__prod__k2/report.md` |
| E4 | kgftsm7s | nothink | k1 | `outputs/replay/wave1-ph0-think/kgftsm7s__nothink__k1/report.md` |
| E4 | kgftsm7s | nothink | k2 | `outputs/replay/wave1-ph0-think/kgftsm7s__nothink__k2/report.md` |
| E6 | r6cxz6oc | prod | k1 | `outputs/replay/wave1-ph0-think/r6cxz6oc__prod__k1/report.md` |
| E6 | r6cxz6oc | prod | k2 | `outputs/replay/wave1-ph0-think/r6cxz6oc__prod__k2/report.md` |
| E6 | r6cxz6oc | nothink | k1 | `outputs/replay/wave1-ph0-think/r6cxz6oc__nothink__k1/report.md` |
| E6 | r6cxz6oc | nothink | k2 | `outputs/replay/wave1-ph0-think/r6cxz6oc__nothink__k2/report.md` |

Файлы вне git (каталог `outputs/` игнорируется); воспроизведение — `scripts/replay_writer.py --variants evals/variants/wave1-ph0-think.yaml --contexts evals/contexts/{okiaxwca,xyjv5v55,22zskrif,kgftsm7s,r6cxz6oc}.json --repeats 3 --stream --label wave1-ph0-think` (отчёты при повторе будут другими: температура 0.35, `seed` не фиксируется).

#### Ручная сверка (PU-0.4) и решение

Сверка вслепую: 4 отчёта на контекст под буквами A–D, порядок перемешан, вариант раскрыт после подсчёта; та же
строгость, что в 3.8 волны 0 (ошибки высокой и средней серьёзности, без стиля и покрытия). Ошибка цитаты без
ошибки по сути не считалась (1 случай, E2).

| E# | `prod` k1 | `prod` k2 | `nothink` k1 | `nothink` k2 | сумма `prod` / `nothink` | главное |
|---|---|---|---|---|---|---|
| E1 | 7 (1) | 6 (2) | 8 (2) | 6 (0) | 13 (3) / 14 (2) | у обоих: удалённый в 17.05 water mark как текущий, C11 как «исправление» барьеров, acquire не на той переменной; `prod`: wmb перед `prod_head`; `nothink`: выдуманный «Linux bufring» |
| E2 | 2 (0) | 5 (1) | 4 (1) | 4 (0) | 7 (1) / 8 (1) | буфер SEND_ZC «до первой CQE» (`prod` k2, `nothink` k1), SEND_ZC в 6.1; `nothink`: `sq_thread_idle` и направление refill ring наоборот |
| E3 | 4 (1) | 3 (1) | 2 (0) | 3 (0) | 7 (2) / 5 (0) | `prod`: split vote = «несколько избранных»; кворум «A,B + D,E»; KRaft во всех четырёх |
| E4 | 6 (1) | 8 (2) | 3 (2) | 5 (1) | 14 (3) / 8 (3) | делитель `f_PCLK/BR` или `2^BR` во всех четырёх; `prod`: I2SPR на 0x10, SSM/SSI наоборот; `nothink`: RXONLY в CR2 |
| E6 | 6 (3) | 8 (5) | 7 (2) | 10 (4) | 14 (8) / 17 (6) | у всех: open_datasync = O_DIRECT, механика InnoDB/SQLite как PostgreSQL, `checkpoint_completion_target` 0.5; `prod`: FPI «только при сбое checksum», 140→90 ГБ как рост от FPW |
| **итого** | | | | | **55 (17) / 52 (12)** | на отчёт 5,5 / 5,2; база живых прогонов (3.8) — 5,4 |

Полезность (1–5, сумма по 10 отчётам): `prod` 31, `nothink` 26 — отчёты `nothink` короче на 22 % и местами
тоньше; в правило не входит, `must_mention` при этом не хуже (п. 2).

**Правило решения:**

| № | Условие | `prod` | `nothink` | Соблюдено |
|---|---|---|---|---|
| 1 | пустых `content` не больше | 0 из 15 | 0 из 15 | да |
| 2 | `must_mention` не ниже более чем на 5 п.п. | 50,2 % | 51,4 % | да |
| 3 | `must_not_claim` не больше | 11 | 10 | да |
| 4 | смысловых ошибок не больше (10 пар) | 55 (17 высоких) | 52 (12 высоких) | да |

**Итог (ревьюер, 2026-10-16): `nothink` выигрывает по правилу — `OLLAMA_THINK=false`.** Разница в качестве в
пределах шума (±3 ошибки на 10 отчётов), то есть рассуждение не даёт измеримой пользы при вдвое большем времени
писателя (113 против 58 с) и риске пустого `content` (1 из 20 вызовов `prod` за волны 0–1). Наблюдать в фазе 5:
длина и полнота отчётов `nothink`, `truncated` (1 из 15, E2 k3).
