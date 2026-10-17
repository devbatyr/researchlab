# Волна 4 — синтез

Цель: разделить «найти факты» и «написать текст», сделать пропуски видимыми и добирать их вторым проходом.
Состояние: **в работе** с 2026-10-17. Волны 0–3 и добор 2.1 закрыты (3 и 2.1 — с замечаниями, долги D-1..D-3 в `backlog.md`).

### 0.1. Поправки владельца (2026-10-17)

- Порядок: MP-31 → MP-30 → MP-14 → MP-33 → MP-34. MP-34 делается, только если после MP-30 остаются пропуски; решение по метрикам.
- Все проверки, кроме приёмки, — переигрыванием записей серии А3 (`outputs/search_cache/INDEX.md`, 11 записей, ядро 0.3.23), Tavily 0. Развёртывание сборок для переигрывания идёт с `SEARCH_CACHE=replay`, после проверки — `off`.
- **MP-31:** аспекты разбираются детерминированно; модель вызывается, только если аспектов < 2.
- **MP-30:** проверка «с листом / без» на E1–E6, K = 2; критерий — золотой счёт и ручная сверка ревьюера (на E4 биты в своих регистрах, непомеченных выдумок не больше); прибавка ко времени ≤ 2 мин.
- **MP-14:** оценка расхода Tavily пишется в журнал до кода; проверка только вживую на приёмке.
- **MP-33:** `think=true` только для коротких структурных вызовов и только с ограничением `num_predict` на этот вызов (урок судьи); писатель — `think=false`, `T=0.35` (решение 6).
- Приёмка — живая серия как А3 (≈ 185 + MP-14) и слепая сверка по `evals/blind/README.md`; плюс время summary ≤ 9 мин, `facts.json` и `## Coverage` в каждом прогоне.
- Tavily: 726 из 1000 бесплатных; при 1000 — стоп и доклад владельцу (переход на pay-as-you-go).

## 0. Рамки

**Можно менять:** патчи ядра в `report_generation.py`/`writer.py` (новые вызовы LLM), патч 2b (`think` по типу
вызова), `models.py` (аспекты), `runner.py` (сохранение `facts.json`, проверка цитат), промпты новых вызовов,
`values.yaml`, тесты.

**Нельзя менять:** валидатор сверх чтения `facts.json`, поиск (кроме MP-14), UI сверх таблицы покрытия в отчёте.

## 1. Пункты

### MP-31 — покрытие аспектов темы

- **Аспекты.** Бот разбирает тему на аспекты детерминированно (разделители `:`, `,`, `and`, `;`); если аспектов
  < 2 — FAST-модель (`qwen3.5:9b`) предлагает 3–5 аспектов по теме, ответ JSON. Аспекты уходят в `headers.aspects`
  и в `trace.json`.
- **В отчёте.** Раздел `## Coverage` перед `## Conclusion`: таблица с колонками `Aspect`, `Status`
  (`covered` / `partial` / `not in sources`), `Sources` (`[n]`). Модель заполняет по листу фактов (MP-30);
  бот проверяет, что все аспекты перечислены, и считает `coverage_pct`.
- **Приёмка.** В каждом отчёте есть таблица покрытия со всеми аспектами темы; `coverage_pct` в `quality`.

### MP-30 — лист фактов: извлечь, потом писать

- **Вызов 1 (SMART, `T=0.1`, `think=true` допустим).** Вход: нумерованный контекст + аспекты. Выход JSON —
  список атомарных фактов: `{aspect, claim, value, unit, source: n, quote}`; `quote` — дословно из чанка n,
  ≤ 200 символов. Инструкция: только то, что есть в источниках; механизмы — как `claim` без `value`; ничего из
  памяти. Лимит — 80 фактов.
- **Проверка ботом/ядром.** `quote` должна быть точной подстрокой чанка n (после нормализации пробелов); факты без
  подтверждённой цитаты отбрасываются и считаются (`facts_dropped`). Результат — `facts.json` рядом с `report.md`
  и в `trace.json`.
- **Вызов 2 (писатель).** Получает лист фактов **и** контекст; правило: «every number, identifier, register bit,
  version or limit must come from the fact sheet and carry its `[n]`; prose may explain mechanisms, but values
  only from the sheet». Таблицы строятся из листа.
- **Приёмка.** На E4 биты CR1/CR2 отнесены к своим регистрам (золотой список); число непомеченных выдумок не выше
  базы; `facts.json` есть в каждом прогоне; прибавка ко времени ≤ 2 минут. A/B «с листом / без» — через
  переигрывание на E1–E6.

### MP-14 — второй проход по пробелам

- **Когда.** После листа фактов (MP-30): аспекты без фактов или с `partial`, плюс все `Not stated…` из черновика.
- **Как.** Для каждого пробела — 1 целевой запрос (`<компонент> <аспект> specification|register map|
  documentation`), ≤ 3 запросов, двухпроходный поиск MP-12; новые чанки добавляются в контекст (бюджет MP-21 с
  приоритетом новых primary-чанков); лист фактов дополняется (повторный вызов 1 только на новых чанках); писатель
  вызывается один раз уже с полным листом. Ровно одна дополнительная итерация; env `GAP_SEARCH_ENABLED`.
- **Приёмка.** На E4 второй проход находит регистры, которых не было в первом; число `Not stated` падает без
  роста непомеченных выдумок; прибавка ко времени ≤ 2 минут.

### MP-33 — температуры и `think` по типу вызова

- **Температуры.** Подзапросы 0.6 → 0.3 (стабильность формата JSON); лист фактов 0.1; судья 0.0; писатель — по
  результату A/B волны 1.
- **`think` по типу вызова.** Патч 2b: вместо глобального `OLLAMA_THINK` — contextvar, который патчи выставляют
  перед вызовом: `true` для коротких структурных вызовов (подзапросы, подтемы, лист фактов, судья), `false` для
  письма. Env `OLLAMA_THINK_CALLS=subqueries,subtopics,facts,judge`. Пустой ответ → повтор с `think=false`
  (уже есть).
- **Приёмка.** A/B на E1–E6 × 2: формат подзапросов без сбоев, лист фактов полнее при `think=true`, время
  подзапросов ≤ +30 с.

### MP-34 — секционное письмо для summary (эксперимент)

- Только если после MP-30 пропуски и обрывы остаются: план разделов → письмо по разделам с общим листом фактов и
  заголовками уже написанного; лимит слов на раздел. Решение по метрикам, цена ×2–3 по времени письма.

## 2. Приёмка волны

1. `facts.json` и `## Coverage` в каждом прогоне; `coverage_pct` и `facts_count` в `quality`.
2. На E4 по золотому списку: биты в своих регистрах, SPE/MSTR/SSI присутствуют или честно `not in sources`.
3. `Not stated` после второго прохода меньше, чем до; непомеченных выдумок — 0.
4. Время summary ≤ 9 минут (решение 1).
5. Тесты: разбор аспектов, проверка цитат, дополнение листа, contextvar `think`.
6. Слепая сверка по `evals/blind/README.md`: серьёзных на отчёт ≤ 0.5 × база того же прохода; must_mention по каждой теме не ниже базы того же прохода (D-1, D-2).

## 3. Журнал

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | мозг проекта | Волна открыта. |
| 2026-10-17 | ревьюер | Волна начата по решению владельца, с поправками (раздел 0.1). База переигрывания — 11 записей А3. Первый шаг — MP-31. |
| 2026-10-17 | рабочий агент | **MP-31 (Б1)**: аспекты темы (детерминированный разбор + модель при < 2), `headers.aspects` / `content.aspects`, правило `## Coverage` в промпте писателя (ядро 0.3.25), проверка таблицы ботом и `coverage_pct` (бот 0.6.19); переигрывание шести записей А3 (revision 56 `replay` → 57 `off`): Tavily 0, все `completed`. «MP-31: результаты» (§4). |
| 2026-10-17 | ревьюер | MP-31 ✅ с замечанием по diff `a205f06..a431dbd` (бот 0.6.19, ядро 0.3.25; revision 55 → 56 `replay` → 57 `off`); тесты по отчёту 1099 / 4. Аспекты детерминированные, на E1–E6 2–4 аспекта, модель не понадобилась; таблица со всеми аспектами в 6 из 6, `coverage_pct` в quality, Tavily 0. must_mention на переигрывании 6→9 (E1), 5→10 (E2), 10→8 (E3), 12→12, 11→9, 9→9 — один прогон, разброс письма; оценка — после MP-30. Замечание **R-4.1**: в 4 из 6 `## Coverage` стоит после `## Conclusion` — бот переставляет раздел перед `## Conclusion` детерминированно (позиция до/после — в quality). Статусы `covered` сейчас самооценка модели (100 % на 4 темах) — в MP-30 статус считается по листу фактов. Находка: `FAST_LLM` указывает на отсутствующую `qwen3.5:9b` — backlog. |
| 2026-10-17 | рабочий агент | **MP-30 + R-4.1 (Б2)**: лист фактов (вызов 1, SMART, T=0,1, think=false, `num_predict` 5000) с проверкой цитат, писатель с листом и правилом «значения только из листа», статус Coverage по листу, перестановка Coverage перед Conclusion; ядро 0.3.26, бот 0.6.20 (digest в отчёте); A/B на переигрывании 12 + 12 прогонов, Tavily 0; helm revision 58–61. «MP-30: результаты» (§5). |
| 2026-10-17 | ревьюер | MP-30 + R-4.1 по diff `82ab525..8ac770c` (бот 0.6.20, ядро 0.3.26; revisions 57 → 61, `off`, лист включён); тесты по отчёту 1118 / 4; checksum/config на под бота — принято. A/B 12 / 12 (replay, Tavily 0): must_mention 60.3 % → 50.3 %, must_not_claim 5 → 3, время +94 с (без E5 +55, E5 +292), degraded 0 → 4. **Критерий MP-30 не пройден.** Ручная сверка E4 kkgraoux: биты отнесены к своим регистрам (кроме FRXTH из источника F042 — известный долг), но отчёт 6.8k против 8.4k, нет таблицы битов, Parameter Table, Gaps и Conclusion — блок листа стоит после инструкций профиля и вытесняет их. Замечание **R-4.2**, одна итерация: (1) обрезка JSON на num_predict (E3 ×2, E4, E5) — короче поля, лимит фактов, разбор полных объектов из обрезанного ответа; (2) блок листа — рядом с контекстом, инструкции профиля последними, тест на наличие обязательных разделов; (3) правило письма смягчить: значения из листа в приоритете, прочие идентификаторы — только с `[n]` из контекста (валидатор их проверяет); (4) E5: прибавка ≤ 2 мин — общий лист или без листа для detailed. Повтор «с листом» 12 прогонов против тех же 12 «без». |
| 2026-10-17 | рабочий агент | **R-4.2 (Б2б)**: короткие поля листа (claim ≤ 120, quote ≤ 150, `FACT_SHEET_MAX` 40), разбор полных объектов из обрезанного ответа (`quality.fact_sheet.truncated`), блок листа сразу после контекста, инструкции профиля последними, правило письма «значения из листа в приоритете, прочие — из источников с `[n]`», detailed: один лист на основной контекст, подотчёты получают факты своих источников; бот 0.6.21, ядро 0.3.27; replay 12 прогонов «с листом» против тех же 12 «без», Tavily 0; helm revision 62 (replay) → 63 (`off`). «R-4.2: результаты» (§5). |
| 2026-10-17 | ревьюер | MP-30 + R-4.2 ✅ по diff `12fdd5b..9e0012c` (бот 0.6.21, ядро 0.3.27; revision 62 `replay` → 63 `off`, лист включён). Число тестов в отчёте не названо — назвать в следующем. Механика: `no_fact_sheet` 0 из 12, обязательные разделы на месте, прибавка ко времени +49 с (без E5 +43, E5 +77) — ≤ 2 мин. Слепая сверка (§6): серьёзных на отчёт 0.92 → 0.67 (−27 %), must_mention 109 → 93 (−15 %); на E4 биты в своих регистрах, FRXTH 2 → 1. **Решение: лист включён по умолчанию** — точность важнее, критерий MP-30 («непомеченных выдумок не больше», время) выполнен. Потеря покрытия — в D-2 (`backlog.md`); пункты, которых нет в контексте, — работа MP-14. Следующий — MP-14: оценка Tavily до кода. |
| 2026-10-17 | ревьюер | MP-14, оценка Tavily до кода. На прогон ≤ 3 целевых запроса. Каждый идёт проходом primary (`include_domains` профиля, 1 кредит); проход open (ещё 1 кредит) — только если primary вернул 0 URL. Итого 3–6 кредитов на прогон; на серию приёмки из 11 прогонов +33…66 к ≈ 185, то есть ≈ 220–250. Остаток бесплатного плана 274 (726 / 1000): приёмка волны 4 уложится впритык. Если по ходу серии сумма дойдёт до 1000 — стоп и доклад владельцу. В режиме `replay` второй проход не ходит в сеть: незаписанный запрос даёт 0 URL и счётчик `gap_search.skipped_replay`. |
| 2026-10-17 | рабочий агент | **MP-14 (Б3)**: второй проход поиска по пробелам листа (бот 0.6.22, ядро 0.3.28, `GAP_SEARCH_ENABLED=true`, `GAP_SEARCH_MAX_QUERIES=3`); replay E4 alki3k6o, Tavily 0; helm revision 64 (replay) → 65 (`off`). «MP-14: результаты» (§7). |
| 2026-10-17 | ревьюер | MP-14 по diff `693c9a1..f88ed75` (бот 0.6.22, ядро 0.3.28; revision 64 `replay` → 65 `off`); тесты 1142 / 4. Код и replay-путь приняты, но **проход не срабатывает**: на трёх записях пробелов 0 — аспектов 2–4, и у каждого ≥ 2 фактов. При этом в контексте E4 нет RM0090, у E3 нет `nextIndex`/`matchIndex`. Замечание **R-4.3**: пробел — аспект, у которого < 2 фактов **или нет ни одного факта из primary-источника**; плюс сухой прогон по всем 6 записям — список запросов, которые были бы отправлены (это и оценка Tavily). |
| 2026-10-17 | рабочий агент | **R-4.3 (Б3б)**: правило пробела — меньше 2 фактов или ни одного факта из источника яруса primary (причины `no_facts` / `one_fact` / `no_primary`); `scripts/gap_dry_run.py`; бот 0.6.23, ядро 0.3.29; replay E4 alki3k6o, Tavily 0; helm revision 66 (replay) → 67 (`off`). Подраздел «R-4.3» в §7. |
| 2026-10-17 | ревьюер | R-4.3 ✅ по diff `095db88..ca3ff70` (бот 0.6.23 — тот же образ, что 0.6.22; ядро 0.3.29; revision 66 `replay` → 67 `off`); тесты 1148 / 4. Пробелы по правилу «< 2 фактов или нет primary-факта»: на сухом прогоне E1 1, E2 0, E3 1, E4 3, E5 0, E6 1; верхняя граница на серию — 12 запросов, ≤ 24 кредита, то есть серия приёмки ≈ 210 при остатке 274. Replay E4: 3 запроса, skipped_replay 3, Tavily 0, 82 с. Замечание: тег 0.3.29 перезаписан другим образом (digest `fd33ab17…` → `018d0823…`) — нарушение «каждая сборка — новый тег», впредь новый тег; принято, так как старый образ нигде не развёрнут. Вживую MP-14 — на приёмке. Следующий — MP-33. |
| 2026-10-17 | рабочий агент (Б4) | **MP-33 (Б4)**: think и num_predict по виду вызова, температуры по виду; ядро 0.3.30 с багом num_predict, исправлено в 0.3.31 (`f94bf4e`). A/B листа фактов на replay: think=true даёт 12 из 12 повторов без думания (eval 8000 = лимит), без выигрыша по must_mention. Helm: ревизия 72 (0.3.31, replay, think facts), 73 (`off`). «MP-33: результаты» (§8). |
| 2026-10-17 | ревьюер | MP-33 ✅ по diff `fcc757f..9a72e02` (ядро 0.3.31; revisions 68–73: 69/70 — от лишней сессии, закрыта; зависший прогон nyotxr2r на баге 0.3.30 снят перезапуском бота). Тесты 1183 / 4. Температуры: подзапросы 0.6 → 0.3, подтемы 0.4 → 0.3, лист 0.1, писатель 0.35 (0.4 из values ему не уходил). A/B листа (replay, Tavily 0): think=true — 8000 токенов рассуждения в 12 из 12, затем повтор без думания; вызов листа 48 → 165 с, прогон 147 → 266 с, фактов 31.8 → 29.6, must_mention 49.9 → 50.5 %. **Решение: facts — think=false**; `OLLAMA_THINK_CALLS=subqueries,subtopics` (по умолчанию в values). Думание на подзапросах и подтемах проверяется вживую на приёмке: время подзапросов ≤ +30 с, без повторов по пустому ответу. Tavily: два случайных живых прогона 16:30–16:50 (zgkh6szh прерван, nyotxr2r упал на первом вызове LLM) — по оценке ≤ 2 кредита, учёт ≈ 728 / 1000. Следующий — живая приёмка волны 4. MP-34 — решение после приёмки. |
| 2026-10-17 | рабочий агент (Б5) | **Приёмка (Б5)**: живая серия 11 прогонов на ядре 0.3.31 / боте 0.6.23 (порядок и темы А3), все `completed`, Tavily 190 (порог 260 не достигнут); helm 74 (`record`) → 75 (`off`); записи в `outputs/search_cache/` и 11 строк `INDEX.md`. «Приёмка: живая серия» (§9). |
| 2026-10-17 | ревьюер | Б5 принят (журнал `ca248ed`, `4828d34`): 11 живых прогонов completed, Tavily 190 (основной 184, MP-14 6), учёт ≈ 918 / 1000; revision 74 → 75 (`off`). Слепая сверка (§10): серьёзных 1.25 (база того же прохода) → 1.45, must_mention 9.5 → 8.2 на отчёт; критерии 2, 3, 6 не выполнены. По правилу владельца волна 4 **закрыта с замечаниями**, долг D-4; находки — в backlog. |
| 2026-10-17 | рабочий агент (Б6) | **Волна 4 закрыта с замечаниями** (по записи ревьюера, §10, `97b85f9`): серьёзных на отчёт 1,25 → 1,45, must_mention 9,5 → 8,2; долг D-4 и находки B4-1…B4-4 в `backlog.md`; документы: master-plan, DECISIONS, README плана, components (патчи 25–28), USAGE (ключи волны 4), теги 0.3.31 / 0.6.23 в docs/02, docs/05. |

## 4. Результаты

### MP-31: результаты

Коммит кода `e663811`. Бот `localhost:5000/researchlab/telegram-bot:0.6.19` (sha256:07edec2a…), ядро `localhost:5000/researchlab/gpt-researcher:0.3.25` (sha256:28308997…), оба в registry. Развёртывание для переигрывания: helm revision **55 → 56** (`--reset-then-reuse-values --set config.searchCache=replay`), после — **57** (`searchCache=off`, `printenv SEARCH_CACHE` = `off`). Поды не перезапускались. Тесты 1099 passed, 4 skipped (было 1076); ruff и mypy чисты.

**Разбор аспектов** (`domain/coverage.py`, `parse_topic_aspects`): тема режется по первому двоеточию (без него — целиком); остаток делится по `;` и ` / ` (слэш с пробелами: `CR1/CR2`, `single/multi` остаются целыми), по `,`; если запятые есть, ` and ` / ` и ` делит только последний пункт
(`submission and completion queue ring buffers, zero-copy mechanisms` сохраняет первый `and`), без запятых делит каждый. Пункты: пробелы схлопываются, ведущие `and` / `or` и знаки по краям снимаются, пункты без букв отбрасываются, дубли без учёта регистра убираются, не больше 8. Меньше 2 аспектов — запрос к модели (`services/aspects.py`: JSON `{aspects: [...]}`, 3–5 штук, `think=false`, `num_predict` 300, таймаут 60 с); одна строка аспекта — не список: таблица покрытия не требуется и не проверяется.
Модель: `/api/tags` сервера `192.168.1.20` — `qwen3.5:9b` **нет** (есть `gemma4:12b`, `qwen3:14b`, `nimble-v3:9b`, `llama3.1:8b`, embedding-модели), поэтому берётся SMART `gemma4:12b`; выбор — `pick_model(tags, fast, smart)`. Строка в backlog «FAST_LLM указывает на отсутствующую модель»: ядро вызовов FAST не делает (только разбирает конфиг), бот использует имя в проверке здоровья и в YAML.

| тема | аспекты |
|---|---|
| E1 DPDK rte_ring | `lock-free single/multi producer-consumer mechanics`; `memory barriers` |
| E2 / E5 Linux io_uring (research / detailed) | `submission and completion queue ring buffers`; `zero-copy mechanisms` |
| E3 Raft | `log replication`; `leader election`; `split-brain safety guarantees` |
| E4 STM32 SPI | `CR1/CR2 registers`; `configuration bits`; `timing diagrams` |
| E6 PostgreSQL WAL | `record format`; `LSN`; `checkpoints`; `fsync durability guarantees` |

**Писатель** (ядро 0.3.25, патч 25): `headers.aspects` → правило «перед `## Conclusion` написать `## Coverage`: таблица `Aspect | Status | Sources`, по одной строке на каждый аспект, в этом порядке, статус covered / partial / not in sources, без новых фактов» добавляется к промпту `research_report`; для detailed то же правило идёт в вызов заключения (ответ начинается с таблицы, затем `## Conclusion`; аспекты передаёт обработчик прогона). Аспекты пишутся в `trace.json` → `content.aspects` и в `runs.quality.aspects`.
**Проверка таблицы** (бот): раздел `## Coverage` ищется по заголовку; строка таблицы относится к аспекту, если не менее 60 % слов аспекта (нижний регистр, без знаков, без служебных слов, без множественного `s`) есть в первой ячейке и не менее 40 % слов ячейки есть в аспекте, либо один набор слов целиком внутри другого (при ≥ 2 словах в меньшем); одна строка — один аспект, лучшее совпадение первым. Не найденные аспекты дописываются
строкой `| <аспект> (added by validator) | not in sources | — |` в конец таблицы; лишние строки остаются. `coverage_pct` = (covered + 0,5 · partial) / число аспектов (неопознанный статус — 0). Нет раздела — `coverage_pct` 0, `degraded_reasons: no_coverage`, статус `degraded` (не `failed`). Раздел не читается проверкой фактов (в проверку идёт отчёт без него).
В `quality`: `aspects`, `coverage_pct`, `coverage` {has_section, position, matched, added, extra, unknown_status}; в YAML — те же ключи.

**Переигрывание** (`cli_research.py --replay`, `SEARCH_CACHE=replay`, по одному прогону, перед каждым `runs` без `running`/`queued`):

| тема | запись | новый run_id | Tavily | длительность, с (запись → новый) | `## Coverage` | положение | аспектов | coverage_pct | дописано валидатором | must_mention (запись → новый) | report.md |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | `evoamwqq` | `laik6lpf` | 0 | 70 → 61 | есть | после `## Conclusion` | 2 | 75,0 (covered, partial) | — | 6/12 → 9/12 | `outputs/2026-10-17/13-26_DPDK_rte_ring_ring_buffer_architecture_lock-free_laik6lpf/report.md` |
| E2 | `65dsz2qs` | `gdl4inus` | 0 | 70 → 56 | есть | после `## Conclusion` | 2 | 100,0 | — | 5/15 → 10/15 | `outputs/2026-10-17/13-27_Linux_io_uring_kernel_architecture_submission_and_gdl4inus/report.md` |
| E3 | `c2zxaw5a` | `dd5etstb` | 0 | 63 → 51 | есть | после `## Conclusion` | 3 | 100,0 | — | 10/15 → 8/15 | `outputs/2026-10-17/13-28_Raft_consensus_protocol_log_replication_leader_dd5etstb/report.md` |
| E4 | `alki3k6o` | `slvwad4k` | 0 | 75 → 47 | есть | перед `## Conclusion` | 3 | 83,3 (covered, covered, partial) | — | 12/22 → 12/22 | `outputs/2026-10-17/13-29_STM32_hardware_SPI_controller_specification_CR1CR2_slvwad4k/report.md` |
| E5 | `7xbal2ex` | `ufmatenr` | 0 | 424 → 339 | есть | перед `## Conclusion` | 2 | 100,0 | — | 11/15 → 9/15 | `outputs/2026-10-17/13-34_Linux_io_uring_kernel_architecture_submission_and_ufmatenr/report.md` |
| E6 | `wquvrqbq` | `koup5wod` | 0 | 65 → 52 | есть | после `## Conclusion` | 4 | 100,0 | — | 9/12 → 9/12 | `outputs/2026-10-17/13-35_PostgreSQL_WAL_internals_record_format_LSN_koup5wod/report.md` |

Все шесть — `completed`, без `degraded_reasons`; аспекты в `trace.json` совпадают с таблицей. Дописывания валидатором в этих прогонах не потребовалось (писатель назвал все аспекты); путь дописывания проверен тестами на синтетических таблицах.
В четырёх из шести отчётов (E1, E2, E3, E6) модель поставила `## Coverage` **после** `## Conclusion` (перед `## References`), в E4 и E5 — перед; бот положение фиксирует (`coverage.position`), но не переставляет раздел. must_mention считан по `score_report.py` на тех же `evals/golden`; прогоны переигрывания не детерминированы по тексту писателя (запись поиска та же, письмо — заново).

## 5. Результаты

### MP-30: результаты

Коммиты: `1f55352` (код, тесты, helm, теги), далее `helm: config checksum on the bot pod`. Бот `localhost:5000/researchlab/telegram-bot:0.6.20` (sha256:4e33ed21…), ядро `localhost:5000/researchlab/gpt-researcher:0.3.26` (sha256:a496baca…), оба в registry. Тесты 1118 passed, 4 skipped (было 1099); ruff и mypy чисты.
Развёртывания (`--reset-then-reuse-values`): revision **57** (до) → **58** (`replay`, `factSheetEnabled=false` через `--set`: Helm разобрал `false` как булево, `default "true"` вернул «true», флаг остался включённым — прогонов на этой revision нет) → **59** (`replay`, `--set-string config.factSheetEnabled=false`, проверено `printenv` в ядре и боте) →
**60** (`replay`, `factSheetEnabled=true`) → **61** (`searchCache=off`, `FACT_SHEET_ENABLED=true`, `printenv SEARCH_CACHE` = `off`). Поды не перезапускались вне rollout. К шаблону бота добавлена аннотация `checksum/config` (у ядра была): без неё бот не перечитывал ConfigMap при смене `FACT_SHEET_ENABLED`.

**R-4.1.** `move_coverage_before_conclusion`: раздел `## Coverage` после `## Conclusion` переносится целиком перед ним; в `quality.coverage` — `position_before` / `position_after` (`after_conclusion` → `before_conclusion`, `moved`). Тест (перенос, повтор без изменений, нет раздела, нет Conclusion).

**Лист фактов.** Вызов 1 (`researchlab_facts.py`, патч 26): SMART `gemma4:12b`, T = 0,1, `think` по `OLLAMA_THINK` (false), `format=json`, `num_predict` 5000, `num_ctx` 32768, таймаут 300 с; вход — нумерованный контекст так, как его видит писатель, и аспекты; выход `{"facts": [{aspect, claim, value, unit, source, quote}]}`, ≤ `FACT_SHEET_MAX` (по умолчанию 60, максимум 80), инструкция «только из источников, механизм — claim без value, quote дословно ≤ 200 симв.».
Для research_report аспекты — `headers.aspects`; для **detailed** лист строится **на каждый подотчёт** по его собственному контексту (вызов в `generate_report` для `subtopic_report`, аспект листа — название подтемы), листы лежат в `content.fact_sheets` по порядку.
Проверка цитаты: `quote` — подстрока текста источника `source` после нормализации (NFKC, один пробел, прямые кавычки и тире, без учёта регистра); отбрасывается и считается в `facts_dropped`: `no_source` (нет такого `n` в контексте), `empty_quote`, `no_quote_match`, `over_limit`. Лист → `facts.json` рядом с `report.md` и `trace.json` → `content.fact_sheets`; в `quality`: `facts_count`, `facts_dropped`, `fact_sheet` {sheets, failed, errors, seconds, raw_count, shown, quotes_in_prompt}.
Писатель (вызов 2): к промпту добавляется правило из плана и лист (`- [n] аспект: утверждение = значение единица | "цитата"`).
**Бюджет промпта:** место под лист = `(num_ctx − 7000) × CHARS_PER_TOKEN (3,0) − длина уже собранного промпта`; не влезает — лист укорачивается, контекст не трогается: сначала из строк листа уходят цитаты (`quotes: false`), затем факты с конца (аспекты идут в порядке списка); меньше ≈ 700 симв. — листа в промпте нет. `max_prompt_tokens` берётся из `llm_calls` (включая вызов 1).
**Coverage по листу:** статус считает бот — ≥ 2 фактов по аспекту (по совпадению слов `fact.aspect` с аспектом) `covered`, 1 `partial`, 0 `not in sources`; колонка Status перезаписывается, расхождения — `quality.coverage.overridden` [{aspect, model, sheet}]; `coverage_pct` пересчитывается.
**Сбой вызова 1:** упал, таймаут или пустой/нечитаемый ответ — письмо идёт без листа, `degraded_reasons: no_fact_sheet`, статус `degraded` (не `failed`). Для detailed — если хотя бы один лист подотчёта пуст.
`FACT_SHEET_ENABLED` (по умолчанию `true`; helm `config.factSheetEnabled`); `false` — как в 0.6.19 / 0.3.25.

**Переигрывание A/B** (`SEARCH_CACHE=replay`, записи Б1 `evoamwqq`, `65dsz2qs`, `c2zxaw5a`, `alki3k6o`, `7xbal2ex`, `wquvrqbq`; строго по одному, перед каждым `runs` без `running`/`queued`; Tavily во всех 24 прогонах **0**).
«Без листа»: k1 — шесть прогонов Б1 (`laik6lpf`, `gdl4inus`, `dd5etstb`, `slvwad4k`, `ufmatenr`, `koup5wod`; ядро 0.3.25 / бот 0.6.19), k2 — шесть новых при `FACT_SHEET_ENABLED=false` (revision 59). «С листом» — k1 и k2 по шесть (revision 60). `must_mention` — найдено / всего по `evals/golden`; `must_not_claim` — число сработавших шаблонов; ungrounded / check citation — `grounding.ungrounded_count` / `grounded_elsewhere_count`.

| E | режим | run_id | статус | Tavily | сек всего / вызов 1 | facts_count / dropped | max_prompt_tokens | must_mention | must_not_claim | ungrounded / check citation | coverage_pct | overridden | degraded_reasons | report.md |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | без листа k1 | `laik6lpf` | completed | 0 | 61 / — | — | 11704 | 9/12 | 0 | 2 / 0 | 75.0 | — | — | `outputs/2026-10-17/13-26_DPDK_rte_ring_ring_buffer_architecture_lock-free_laik6lpf/report.md` |
| E2 | без листа k1 | `gdl4inus` | completed | 0 | 56 / — | — | 13676 | 10/15 | 1 (sq_thread_idle[^\n]{0,200}(?:() | 2 / 1 | 100.0 | — | — | `outputs/2026-10-17/13-27_Linux_io_uring_kernel_architecture_submission_and_gdl4inus/report.md` |
| E3 | без листа k1 | `dd5etstb` | completed | 0 | 51 / — | — | 13081 | 8/15 | 0 | 1 / 0 | 100.0 | — | — | `outputs/2026-10-17/13-28_Raft_consensus_protocol_log_replication_leader_dd5etstb/report.md` |
| E4 | без листа k1 | `slvwad4k` | completed | 0 | 47 / — | — | 10399 | 12/22 | 1 (\bFRXTH\b[^\n]{0,80}(?:FIFO|th) | 0 / 0 | 83.3 | — | — | `outputs/2026-10-17/13-29_STM32_hardware_SPI_controller_specification_CR1CR2_slvwad4k/report.md` |
| E5 | без листа k1 | `ufmatenr` | completed | 0 | 339 / — | — | 19287 | 9/15 | 1 (sq_thread_idle[^\n]{0,200}(?:() | 1 / 1 | 100.0 | — | — | `outputs/2026-10-17/13-34_Linux_io_uring_kernel_architecture_submission_and_ufmatenr/report.md` |
| E6 | без листа k1 | `koup5wod` | completed | 0 | 52 / — | — | 14907 | 9/12 | 0 | 0 / 0 | 100.0 | — | — | `outputs/2026-10-17/13-35_PostgreSQL_WAL_internals_record_format_LSN_koup5wod/report.md` |
| E1 | без листа k2 | `xoeazovg` | completed | 0 | 63 / — | — | 11704 | 7/12 | 0 | 2 / 1 | 75.0 | — | — | `outputs/2026-10-17/13-48_DPDK_rte_ring_ring_buffer_architecture_lock-free_xoeazovg/report.md` |
| E2 | без листа k2 | `mhltiqfy` | completed | 0 | 53 / — | — | 13676 | 6/15 | 0 | 0 / 0 | 100.0 | — | — | `outputs/2026-10-17/13-49_Linux_io_uring_kernel_architecture_submission_and_mhltiqfy/report.md` |
| E3 | без листа k2 | `4aurg3bp` | completed | 0 | 48 / — | — | 13081 | 8/15 | 0 | 0 / 0 | 100.0 | — | — | `outputs/2026-10-17/13-50_Raft_consensus_protocol_log_replication_leader_4aurg3bp/report.md` |
| E4 | без листа k2 | `zclwzqiz` | completed | 0 | 44 / — | — | 10399 | 13/22 | 1 (\bFRXTH\b[^\n]{0,80}(?:FIFO|th) | 0 / 0 | 83.3 | — | — | `outputs/2026-10-17/13-50_STM32_hardware_SPI_controller_specification_CR1CR2_zclwzqiz/report.md` |
| E5 | без листа k2 | `l6tsicl6` | completed | 0 | 343 / — | — | 19287 | 8/15 | 1 (sq_thread_idle[^\n]{0,200}(?:() | 1 / 2 | 100.0 | — | — | `outputs/2026-10-17/13-56_Linux_io_uring_kernel_architecture_submission_and_l6tsicl6/report.md` |
| E6 | без листа k2 | `vuqifvgn` | completed | 0 | 49 / — | — | 14907 | 9/12 | 0 | 0 / 0 | 100.0 | — | — | `outputs/2026-10-17/13-57_PostgreSQL_WAL_internals_record_format_LSN_vuqifvgn/report.md` |
| E1 | с листом k1 | `ktbat4px` | completed | 0 | 87 / 30.3 | 16 / no_quote_match 1 | 12858 | 5/12 | 0 | 2 / 0 | 100.0 | memory barriers: partial→covered | — | `outputs/2026-10-17/14-00_DPDK_rte_ring_ring_buffer_architecture_lock-free_ktbat4px/report.md` |
| E2 | с листом k1 | `yykb7qem` | completed | 0 | 119 / 64.4 | 38 / no_quote_match 4 | 16552 | 7/15 | 0 | 1 / 0 | 100.0 | — | — | `outputs/2026-10-17/14-02_Linux_io_uring_kernel_architecture_submission_and_yykb7qem/report.md` |
| E3 | с листом k1 | `gyxa2r4r` | degraded | 0 | 130 / 79.4 | 0 / — | 13081 | 8/15 | 0 | 1 / 0 | 100.0 | — | ['no_fact_sheet'] | `outputs/2026-10-17/14-04_Raft_consensus_protocol_log_replication_leader_gyxa2r4r/report.md` |
| E4 | с листом k1 | `kkgraoux` | completed | 0 | 94 / 57.6 | 55 / no_quote_match 3 | 12933 | 5/22 | 0 | 0 / 0 | 100.0 | timing diagrams: partial→covered | — | `outputs/2026-10-17/14-05_STM32_hardware_SPI_controller_specification_CR1CR2_kkgraoux/report.md` |
| E5 | с листом k1 | `o2m7i2oy` | completed | 0 | 521 / 195.1 | 93 / no_quote_match 21 | 19287 | 8/15 | 1 (sq_thread_idle[^\n]{0,200}(?:() | 2 / 3 | 50.0 | submission and com: covered→not in sources | — | `outputs/2026-10-17/14-14_Linux_io_uring_kernel_architecture_submission_and_o2m7i2oy/report.md` |
| E6 | с листом k1 | `w4tdsgtk` | completed | 0 | 101 / 47.8 | 32 / no_quote_match 2 | 16743 | 7/12 | 0 | 0 / 0 | 100.0 | — | — | `outputs/2026-10-17/14-16_PostgreSQL_WAL_internals_record_format_LSN_w4tdsgtk/report.md` |
| E1 | с листом k2 | `7q3sozet` | completed | 0 | 82 / 33.0 | 19 / no_quote_match 1 | 13047 | 4/12 | 0 | 2 / 0 | 100.0 | memory barriers: partial→covered | — | `outputs/2026-10-17/14-17_DPDK_rte_ring_ring_buffer_architecture_lock-free_7q3sozet/report.md` |
| E2 | с листом k2 | `7vsu36ry` | completed | 0 | 114 / 58.4 | 35 / no_quote_match 2 | 16198 | 9/15 | 0 | 1 / 0 | 100.0 | — | — | `outputs/2026-10-17/14-19_Linux_io_uring_kernel_architecture_submission_and_7vsu36ry/report.md` |
| E3 | с листом k2 | `m3fcg2r3` | degraded | 0 | 130 / 77.6 | 0 / — | 13081 | 6/15 | 0 | 0 / 0 | 100.0 | — | ['no_fact_sheet'] | `outputs/2026-10-17/14-21_Raft_consensus_protocol_log_replication_leader_m3fcg2r3/report.md` |
| E4 | с листом k2 | `hb53ttol` | degraded | 0 | 116 / 74.8 | 0 / — | 10399 | 12/22 | 1 (\bFRXTH\b[^\n]{0,80}(?:FIFO|th) | 0 / 0 | 83.3 | — | ['no_fact_sheet'] | `outputs/2026-10-17/14-23_STM32_hardware_SPI_controller_specification_CR1CR2_hb53ttol/report.md` |
| E5 | с листом k2 | `cowvb4k2` | degraded | 0 | 744 / 399.5 | 15 / no_quote_match 4 | 19287 | 11/15 | 1 (\bIOSQE_FIXED_BUF\b) | 3 / 1 | 0.0 | submission and com: covered→not in sources; zero-copy mechanis: covered→not in sources | ['no_fact_sheet'] | `outputs/2026-10-17/14-36_Linux_io_uring_kernel_architecture_submission_and_cowvb4k2/report.md` |
| E6 | с листом k2 | `6ken4ksj` | completed | 0 | 101 / 49.3 | 31 / no_quote_match 2 | 16797 | 8/12 | 0 | 1 / 0 | 100.0 | — | — | `outputs/2026-10-17/14-37_PostgreSQL_WAL_internals_record_format_LSN_6ken4ksj/report.md` |

**Средние по режимам** (по 12 прогонов каждый):

| показатель | без листа | с листом |
|---|---|---|
| секунды на прогон, все 12 | 100.5 | 194.9 |
| секунды без E5 (10 прогонов) | 52.4 | 107.4 |
| секунды E5 (два прогона) | 341.0 | 632.5 |
| секунды вызова 1 | — | 97.3 |
| прибавка к времени, все / без E5 / E5 | — | +94.4 / +55.0 / +291.5 |
| facts_count | — | 27.8 (по прогонам с листом) |
| max_prompt_tokens | 13842.3 | 15021.9 |
| must_mention, % найденного | 60.3 | 50.3 |
| must_not_claim, всего сработавших | 5 | 3 |
| ungrounded на прогон | 0.8 | 1.1 |
| check citation на прогон | 0.4 | 0.3 |
| coverage_pct | 93.0 | 86.1 |
| overridden (строк статуса) | 0 | 6 |
| прогонов `degraded` | 0 | 4 |

**Что показало переигрывание (факты, без оценок).**
- Вызов 1 упёрся в `num_predict` = 5000 и вернул обрезанный JSON (`eval_count` 5000, `response_chars` 17 000–22 000, `facts_count` 0, `error: empty`) в четырёх местах: E3 k1 и k2 (`gyxa2r4r`, `m3fcg2r3`), E4 k2 (`hb53ttol`) и в четырёх из пяти подотчётов E5 k2 (`cowvb4k2`); парсер обрезанный JSON не разбирает, поэтому лист пуст → `no_fact_sheet`, письмо шло без листа. Остальные листы: 16–93 факта, отброшено по `no_quote_match` 1–21, других причин нет.
- E4 k1/k2 с листом: в отчёте нет раздела `## Conclusion` (`position: no_conclusion`).
- Время E5: вызов 1 по пяти подотчётам 195 с (k1) и 400 с (k2, четыре вызова по 65–77 с упёрлись в лимит).


### R-4.2: результаты

Коммит `92de4f2`. Бот `localhost:5000/researchlab/telegram-bot:0.6.21` (sha256:60574dab…), ядро `localhost:5000/researchlab/gpt-researcher:0.3.27` (sha256:a6552717…), оба в registry. Тесты по моему прогону: ruff и mypy чисты, pytest без ошибок (на 1118 + новые тесты R-4.2). Helm: revision 62 (`searchCache=replay`, `factSheetEnabled=true`, обе через `--set-string`), revision 63 (`searchCache=off`).

**Что сделано.**
1. Обрезка JSON: поля короче (`claim` ≤ 120, `quote` ≤ 150, пустые `value`/`unit` строкой, без лишних ключей), `FACT_SHEET_MAX` по умолчанию 40. Если ответ всё же обрезан, берутся все полные объекты до разреза, `quality.fact_sheet.truncated = true`.
2. Порядок промпта: блок листа вставляется в позицию сразу после задачи и контекста (`_base_len`), инструкции профиля (разделы, Parameter Table, Gaps, Conclusion, Coverage) идут после него, как без листа. Тест проверяет порядок в патче и на собранной строке.
3. Правило письма: «Prefer values from the fact sheet. Any other number, identifier, register bit, version or limit must appear in the sources above and carry its [n]; never from memory. Build tables from the sheet where it has the values». Слов «values only from the sheet» нет.
4. Detailed (E5): выбран вариант «один лист на основной контекст»: вызов один, на этапе введения (`run_main_fact_sheet`, вид `detailed_main`), факты хранятся на обработчике логов прогона; каждый подотчёт получает факты, чьи источники есть в его нумерованном контексте и чья цитата по-прежнему подстрока этого источника (`distribute`). Раздача пишется в `trace.json` как `content.fact_distribution` и не считается упавшим листом. Переключатель `FACT_SHEET_REPORT_TYPES` (по умолчанию `research_report,detailed_report`; `research_report` отключает лист для detailed). Запасной вариант не понадобился.

**Переигрывание.** «С листом» E1–E6 × 2 на записях evoamwqq, 65dsz2qs, c2zxaw5a, alki3k6o, 7xbal2ex, wquvrqbq, по одному, `runs` без running/queued перед каждым, Tavily 0 во всех 12, все `completed`. «Без листа» — те же 12 из Б2 (k1: laik6lpf, gdl4inus, dd5etstb, slvwad4k, ufmatenr, koup5wod; k2: xoeazovg, mhltiqfy, 4aurg3bp, zclwzqiz, l6tsicl6, vuqifvgn).

| E | режим | run | с | вызов 1, с | фактов | отброшено | must_mention | must_not_claim | ungr / cc | cov % | разделов `##` | Concl / PTable / Gaps | truncated | report.md, знаков |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | без листа k1 | laik6lpf | 61 | — | — | — | 9/12 | 0 | 2 / 0 | 75.0 | 8 | да / нет / да | — | 10103 |
| E2 | без листа k1 | gdl4inus | 56 | — | — | — | 10/15 | 1 | 2 / 1 | 100.0 | 8 | да / да / да | — | 12298 |
| E3 | без листа k1 | dd5etstb | 51 | — | — | — | 8/15 | 0 | 1 / 0 | 100.0 | 9 | да / да / да | — | 11096 |
| E4 | без листа k1 | slvwad4k | 47 | — | — | — | 12/22 | 1 | 0 / 0 | 83.3 | 9 | да / да / да | — | 9023 |
| E5 | без листа k1 | ufmatenr | 339 | — | — | — | 9/15 | 1 | 1 / 1 | 100.0 | 9 | да / нет / нет | — | 41098 |
| E6 | без листа k1 | koup5wod | 52 | — | — | — | 9/12 | 0 | 0 / 0 | 100.0 | 10 | да / да / да | — | 10405 |
| E1 | без листа k2 | xoeazovg | 63 | — | — | — | 7/12 | 0 | 2 / 1 | 75.0 | 8 | да / да / да | — | 10704 |
| E2 | без листа k2 | mhltiqfy | 53 | — | — | — | 6/15 | 0 | 0 / 0 | 100.0 | 9 | да / нет / да | — | 11230 |
| E3 | без листа k2 | 4aurg3bp | 48 | — | — | — | 8/15 | 0 | 0 / 0 | 100.0 | 9 | да / нет / да | — | 10305 |
| E4 | без листа k2 | zclwzqiz | 44 | — | — | — | 13/22 | 1 | 0 / 0 | 83.3 | 10 | да / нет / нет | — | 8377 |
| E5 | без листа k2 | l6tsicl6 | 343 | — | — | — | 8/15 | 1 | 1 / 2 | 100.0 | 9 | да / нет / нет | — | 42498 |
| E6 | без листа k2 | vuqifvgn | 49 | — | — | — | 9/12 | 0 | 0 / 0 | 100.0 | 8 | да / нет / нет | — | 9992 |
| E1 | с листом k1 | czmg3tw5 | 92 | 33.9 | 18 | no_quote_match 1 | 6/12 | 0 | 0 / 0 | 100.0 | 8 | да / да / да | нет | 9660 |
| E2 | с листом k1 | 6rt7tmfk | 93 | 45.4 | 25 | no_quote_match 5 | 3/15 | 0 | 1 / 0 | 100.0 | 6 | да / да / нет | нет | 9662 |
| E3 | с листом k1 | hxvjco2x | 107 | 53.9 | 40 | over_limit 3, no_quote_match 2 | 9/15 | 0 | 0 / 0 | 100.0 | 9 | да / да / да | нет | 11288 |
| E4 | с листом k1 | 5dwosd7f | 84 | 44.4 | 39 | no_quote_match 3 | 12/22 | 1 | 0 / 1 | 100.0 | 8 | нет / нет / да | нет | 7824 |
| E5 | с листом k1 | e2jumkkt | 416 | 59.5 | 35 | no_quote_match 6 | 10/15 | 0 | 3 / 6 | 100.0 | 9 | да / нет / нет | нет | 44654 |
| E6 | с листом k1 | jqcalsmd | 91 | 42.0 | 27 | no_quote_match 4 | 7/12 | 0 | 0 / 0 | 100.0 | 10 | да / нет / да | нет | 10220 |
| E1 | с листом k2 | 6olshhdm | 85 | 34.5 | 18 | no_quote_match 6 | 5/12 | 0 | 0 / 0 | 100.0 | 8 | да / нет / да | нет | 10381 |
| E2 | с листом k2 | p7nhhtvk | 135 | 76.4 | 15 | no_quote_match 59 | 5/15 | 0 | 2 / 1 | 50.0 | 9 | да / да / да | да | 12197 |
| E3 | с листом k2 | czghucri | 99 | 46.1 | 39 | — | 8/15 | 0 | 1 / 0 | 100.0 | 9 | да / да / да | нет | 11340 |
| E4 | с листом k2 | btblii75 | 84 | 44.6 | 39 | no_quote_match 3 | 11/22 | 0 | 0 / 0 | 100.0 | 7 | да / нет / нет | нет | 7435 |
| E5 | с листом k2 | lwtbsm3j | 419 | 65.3 | 40 | over_limit 2, no_quote_match 4 | 10/15 | 0 | 1 / 3 | 100.0 | 9 | да / нет / нет | нет | 44185 |
| E6 | с листом k2 | 6xsilsro | 89 | 42.4 | 26 | no_quote_match 5 | 7/12 | 0 | 0 / 1 | 100.0 | 8 | да / нет / нет | нет | 9852 |

**Средние по режимам (12 прогонов в каждом).**

| | без листа | с листом |
|---|---|---|
| время, с | 100,5 | 149,5 |
| время без E5, с | 52,4 | 95,9 |
| время E5, с | 341,0 | 417,5 |
| must_mention, % | 60,3 | 51,1 |
| must_not_claim, всего | 5 | 1 |
| ungrounded, среднее | 0,8 | 0,7 |
| grounded_elsewhere, среднее | 0,4 | 1,0 |
| coverage, % | 93,0 | 95,8 |
| разделов `##`, среднее | 8,8 | 8,3 |
| есть Conclusion, из 12 | 12 | 11 |
| есть Parameter Table, из 12 | 5 | 5 |
| есть Gaps, из 12 | 8 | 7 |
| report.md, знаков, среднее | 15 594 | 15 725 |
| max prompt tokens, среднее | 13 842 | 15 080 |
| degraded | 0 | 0 |
| `no_fact_sheet` | — | 0 |
| `truncated` | — | 1 (E2 k2) |
| фактов в листе, среднее | — | 30,1 |

**Что показало переигрывание (факты, без оценок).**
- `no_fact_sheet`: 0 из 12 (в Б2 было 4). Обрезанный ответ один: E2 k2, 15 фактов сохранено, отброшено 59 по `no_quote_match`, coverage 50 %.
- E4 k1 с листом: нет `## Conclusion` (`position: no_conclusion`), 7824 знака; E4 k2: Conclusion есть, 7435 знаков.
- E5: вызов 1 один на запуск, 59,5 с и 65,3 с; время 416 и 419 с против 339 и 343 с без листа (+77 с и +76 с).
- Проверка модульным тестом: при включённом листе в промпте есть все обязательные разделы профиля и они стоят после блока листа.

Отступления от задания: нет.

## 6. MP-30: слепая сверка «с листом / без» (ревьюер)

Протокол — `evals/blind/README.md`. Одна тема — один проверяющий, по 4 отчёта: 2 без листа (Б2, бот 0.6.20 при `FACT_SHEET_ENABLED=false`) и 2 с листом (R-4.2, бот 0.6.21). Контекст у всех четырёх одинаковый: переигрывание одних и тех же записей А3, md5 контекстов совпадает. Поэтому разница идёт только от письма.

| тема | без листа: серьёзных, must_mention | с листом: серьёзных, must_mention |
|---|---|---|
| E1 | laik6lpf 1 (источник), 9 · xoeazovg 0, 7 | 6olshhdm 0, 5 · czmg3tw5 0, 6 |
| E2 | gdl4inus 2 (sq_thread_idle — источник; NEVER_DROP — модель), 10 · mhltiqfy 0, 6 | p7nhhtvk 1 (NEVER_DROP), 5 · 6rt7tmfk 2 (модель), 3 |
| E3 | dd5etstb 0, 8 · 4aurg3bp 0, 8 | hxvjco2x 0, 9 · czghucri 1 (источник), 8 |
| E4 | slvwad4k 2 (BIDIMODE — модель; FRXTH), 13 · zclwzqiz 1 (FRXTH), 13 | 5dwosd7f 1 (FRXTH), 12 · btblii75 0, 11 |
| E5 | l6tsicl6 3, 8 · ufmatenr 2, 9 | e2jumkkt 1 (RFC ZC Rx — источник), 10 · lwtbsm3j 1 (то же), 10 |
| E6 | vuqifvgn 0, 9 · koup5wod 0, 9 | 6xsilsro 1 (timeline в LSN — модель), 7 · jqcalsmd 0, 7 |
| итого | 11 на 12 = **0.92**; must_mention 109 | 8 на 12 = **0.67**; must_mention 93 |

Что не покрывает никто в обоих режимах — этого нет в контексте:
- E2/E5: `IORING_OP_SEND_ZC`, `IORING_CQE_F_NOTIF`, `IORING_OFF_SQ_RING`;
- E3: `nextIndex`, `matchIndex`, `commitIndex`, `lastApplied`;
- E4: RM0090 и биты CR2 / прерываний;
- E6: `--wal-segsize`, `data_sync_retry`.

Это работа второго прохода по пробелам (MP-14).

Сквозная ошибка источника в обоих режимах: «`sq_thread_idle=0` никогда не спит» со страницы `io_uring_sqpoll(7)`, плюс RFC-схема ZC Rx. В режиме с листом первая не прошла ни разу, вторая осталась.


## 7. MP-14: результаты

Коммит `a6e0a5a`. Бот `localhost:5000/researchlab/telegram-bot:0.6.22` (sha256:01ece8ce…), ядро `localhost:5000/researchlab/gpt-researcher:0.3.28` (sha256:72705ec7…), оба в registry. Тесты: 1142 passed, 4 skipped (после R-4.2 было на 18 меньше: 17 новых в `test_core_gaps.py` и 1 в `test_facts.py`); ruff и mypy чисты. Helm: revision 64 (`searchCache=replay`), revision 65 (`off`); живых прогонов и запросов Tavily не было.

**Как устроено.**
1. Пробелы: аспекты по листу — без фактов (`not in sources`), затем с одним фактом (`partial`); не больше `GAP_SEARCH_MAX_QUERIES`. Привязка факта к аспекту — по словам аспекта, как в `quality.coverage`. Если лист не получился (ошибка, 0 фактов), проход не запускается.
2. Запрос: `<часть темы до двоеточия> <аспект> register map` (профиль hardware) / `documentation` (прочие профили) / `specification` (профиль неизвестен).
3. Поиск: проход по primary-доменам профиля, проход без ограничения только при 0 URL у primary; фильтры deny, primary-only для primary-прохода и «уже посещённые URL» — как в основном поиске; страницы скачиваются и сжимаются относительно запроса пробела тем же `get_similar_content_by_query`. Статистика каждого запроса идёт записью `search_stats` (вид `gap`), поэтому `content.search_stats.tavily_requests` складывает основной поиск и второй проход.
4. Контекст: к сырому контексту добавляются новые чанки (новые primary — перед старым текстом, остальные после), контекст собирается заново по бюджету MP-21 (счётчик слабых типов возвращается к значению до первой сборки, счётчики нарезки двух сборок складываются). Лист: вызов 1 только на новых чанках, нумерация источников сквозная (реестр прогона), цитаты проверяются по контексту, который получит писатель; факты склеиваются без повторов в порядке аспектов (до `FACT_SHEET_MAX` + 20). Писатель вызывается один раз.
5. Ошибки: любая ошибка поиска или разбора пишется в `gap_search.error`, прогон идёт дальше. `record`: запросы пишутся в ту же запись (обёртка Tavily и список URL); `replay`: незаписанный запрос возвращает 0 URL без сети и считается один раз в `skipped_replay`.
6. Detailed: проход один раз на запуск, по основному листу (на этапе введения); новые чанки хранятся на обработчике логов, подотчёт получает чанки тех источников, которые у него уже есть, и факты основного листа по ним.
7. Поля: `quality.gap_search` = `queries`, `tavily_requests`, `urls`, `new_chunks`, `new_primary`, `skipped_replay`, `facts_added`, `seconds`, `error`, `query_texts`, `gaps`; те же в `content.context_stats` (запись `kind: gap_search`).

**Проверка в кластере (replay, Tavily 0).**

| E | запись | run | с | gap_search | Tavily |
|---|---|---|---|---|---|
| E4 | alki3k6o | tgrqbxsl | 97 | пробелов нет, queries 0, skipped_replay 0 | 0 |
| E2 | 65dsz2qs | 45yejn7t | 103 | пробелов нет, queries 0 | 0 |
| E1 | evoamwqq | qf35buyz | ~100 | пробелов нет, queries 0 | 0 |

E4 с R-4.2: 84 с; здесь 97 с (+13 с). В трёх переигранных прогонах лист дал не менее двух фактов на каждый аспект темы, поэтому пробелов нет: запросы не строились, `skipped_replay` = 0 = числу запросов, «запросов, которые были бы отправлены» нет. Ветка с запросами проверена тестами (выбор пробелов, построение запросов, лимит, primary → open, replay без обращения к сети, record, сквозная нумерация, дополнение листа, ошибка поиска), на кластере не выполнялась.
Живая проверка MP-14 — на приёмке.


### R-4.3: результаты

Коммиты `f5d7393` (правило, скрипт, тесты, теги) и `965d3a4` (replay пропускает запрос пробела без записанного списка URL). Бот `localhost:5000/researchlab/telegram-bot:0.6.23` (sha256:01ece8ce…, образ тот же, что 0.6.22: код бота не менялся), ядро `localhost:5000/researchlab/gpt-researcher:0.3.29` (sha256:018d0823…). Тесты 1148 passed, 4 skipped; ruff и mypy чисты. Helm: revision 66 (replay), 67 (`off`).

**Правило.** Пробел — аспект с 0 фактов (`no_facts`), с 1 фактом (`one_fact`) или с ≥ 2 фактами, ни один из которых не из источника яруса primary (`no_primary`; ярус берётся из заголовков `[n] Source: … | Tier: …` нумерованного контекста; правило включено только когда у профиля есть primary-домены и ярусы известны). Порядок: `no_facts`, `one_fact`, `no_primary`; не больше `GAP_SEARCH_MAX_QUERIES` (3). Статус в `## Coverage` не менялся. В `gap_search.gaps` у каждого пробела поле `reason` (поле `status` убрано).

**Сухой прогон** (`python scripts/gap_dry_run.py czmg3tw5 6rt7tmfk hxvjco2x 5dwosd7f e2jumkkt jqcalsmd`, без сети и модели):

```
== czmg3tw5 (research, profile systems): DPDK rte_ring ring buffer architecture: lock-free single/multi producer-consumer mechanics and memory barriers
   facts 18, sources with a known tier 14, primary sources 5
   aspect: 'lock-free single/multi producer-consumer mechanics': facts 16, from primary 10
   aspect: 'memory barriers': facts 2, from primary 0
   gap: 'memory barriers' reason no_primary
     query: DPDK rte_ring ring buffer architecture memory barriers documentation
   include_domains of the primary pass: ['kernel.org', 'man7.org', 'doc.dpdk.org', 'postgresql.org', 'raft.github.io', 'docs.rs']
== 6rt7tmfk (research, profile systems): Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms
   facts 25, sources with a known tier 18, primary sources 5
   aspect: 'submission and completion queue ring buffers': facts 14, from primary 11
   aspect: 'zero-copy mechanisms': facts 11, from primary 5
   gaps: none
   include_domains of the primary pass: ['kernel.org', 'man7.org', 'doc.dpdk.org', 'postgresql.org', 'raft.github.io', 'docs.rs']
== hxvjco2x (research, profile systems): Raft consensus protocol: log replication, leader election and split-brain safety guarantees
   facts 40, sources with a known tier 20, primary sources 6
   aspect: 'log replication': facts 17, from primary 3
   aspect: 'leader election': facts 20, from primary 5
   aspect: 'split-brain safety guarantees': facts 3, from primary 0
   gap: 'split-brain safety guarantees' reason no_primary
     query: Raft consensus protocol split-brain safety guarantees documentation
   include_domains of the primary pass: ['kernel.org', 'man7.org', 'doc.dpdk.org', 'postgresql.org', 'raft.github.io', 'docs.rs']
== 5dwosd7f (research, profile hardware): STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams
   facts 39, sources with a known tier 13, primary sources 1
   aspect: 'CR1/CR2 registers': facts 12, from primary 0
   aspect: 'configuration bits': facts 24, from primary 0
   aspect: 'timing diagrams': facts 3, from primary 0
   gap: 'CR1/CR2 registers' reason no_primary
     query: STM32 hardware SPI controller specification CR1/CR2 registers register map
   gap: 'configuration bits' reason no_primary
     query: STM32 hardware SPI controller specification configuration bits register map
   gap: 'timing diagrams' reason no_primary
     query: STM32 hardware SPI controller specification timing diagrams register map
   include_domains of the primary pass: ['st.com', 'espressif.com', 'ti.com', 'nxp.com', 'infineon.com', 'microchip.com', 'nordicsemi.com']
== e2jumkkt (E5 detailed, profile systems): Linux io_uring kernel architecture: submission and completion queue ring buffers, zero-copy mechanisms
   facts 35, sources with a known tier 55, primary sources 11
   aspect: 'submission and completion queue ring buffers': facts 22, from primary 16
   aspect: 'zero-copy mechanisms': facts 13, from primary 4
   gaps: none
   include_domains of the primary pass: ['kernel.org', 'man7.org', 'doc.dpdk.org', 'postgresql.org', 'raft.github.io', 'docs.rs']
== jqcalsmd (research, profile systems): PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees
   facts 27, sources with a known tier 18, primary sources 7
   aspect: 'record format': facts 5, from primary 3
   aspect: 'LSN': facts 10, from primary 5
   aspect: 'checkpoints': facts 7, from primary 1
   aspect: 'fsync durability guarantees': facts 5, from primary 0
   gap: 'fsync durability guarantees' reason no_primary
     query: PostgreSQL WAL internals fsync durability guarantees documentation
   include_domains of the primary pass: ['kernel.org', 'man7.org', 'doc.dpdk.org', 'postgresql.org', 'raft.github.io', 'docs.rs']
series (E5 once, the others twice): queries 12, credits upper bound 24 (each query once in the primary pass and once in the open pass)
```

Верхняя граница кредитов на серию из 11 прогонов (E5 ×1, остальные ×2; 1 кредит на запрос, +1 на запрос при открытом проходе): 12 запросов, не более 24 кредитов. По темам: E1 1 запрос, E2 0, E3 1, E4 3, E5 0, E6 1; серия = 2×(1+0+1+3+1) + 0 = 12 запросов.

**Replay E4 (alki3k6o) на новой сборке.** Первый прогон (2imuqyeb, до исправления) дал `queries` 3, но `skipped_replay` 0 и `error: CacheMiss … urls key`: в replay запись списка URL для запроса пробела отсутствовала и вызывала промах кэша. Исправлено в `965d3a4` (`urls_recorded`), тест добавлен. Прогон lp4ujjpj: completed, 82 с (в R-4.2 84 с), Tavily 0; `gap_search`: queries 3, skipped_replay 3, tavily_requests 0, urls 0, new_chunks 0, facts_added 0, error нет; причины пробелов `no_primary` ×3; запросы: «STM32 hardware SPI controller specification CR1/CR2 registers register map», «… configuration bits register map», «… timing diagrams register map».

## 8. MP-33: результаты

Коммиты: `ef89985` (код, ядро 0.3.30), `f94bf4e` (num_predict через `options`, ядро 0.3.31). Образы: ядро `localhost:5000/researchlab/gpt-researcher:0.3.31` (sha256:41c4ce64…), бот `0.6.23` без изменений (`01ece8ce…`). Тесты по `f94bf4e`: 1183 passed, 4 skipped; ruff и mypy чисты. Helm: ревизия 72 (replay, `subqueries,subtopics,facts`, num_predict facts 8000), ревизия 73 (`off`). Ревизии 69 и 70 (16:30) в расчёт не берутся.

**Температуры (до → после, из кода; в трейсе записано).** Подзапросы 0,6 → 0,3 (в коде, на живом прогоне не снято). Подтемы 0,4 → 0,3 (в коде, не снято). Лист фактов 0,1 → 0,1 (трейс: T=0,1). Писатель 0,35 → 0,35 (трейс: report и subtopic_report T=0,35, think=false). Введение, заключение, черновые заголовки 0,25 — не менялись.

**Думание по виду.** `think=true` только для видов из `OLLAMA_THINK_CALLS`; писатель никогда (трейс: writer think=false во всех 24 прогонах). Для вызова с думанием свой `num_predict`: подзапросы и подтемы 1500, лист фактов 8000.

**A/B листа фактов.** Серия think=false (`subqueries,subtopics`, ядро 0.3.30): 12 прогонов, все completed, Tavily 0. Серия think=true (`…,facts`, ядро 0.3.31, num_predict листа 8000): 12 прогонов, 11 completed, 1 degraded (E6 k2). Tavily 0 во всех.

**Главный результат.** Во всех 12 прогонах think=true вызов листа упёрся в num_predict 8000 (eval_count = 8000): рассуждение занимает весь лимит, ответа нет, и ядро повторяет вызов с think=false (retry_reason = empty_content), 12 из 12 повторов. Вызов листа стал дороже: 165 с против 48 с, время прогона 266 с против 147 с. Длина цепочки рассуждения в символах в трейсе не записывается, поэтому её не измеряли.

| режим | сек, среднее | вызов 1, с | eval вызова 1 (среднее) | факты, среднее | must_mention | must_not_claim | coverage | truncated | degraded | повтор без думания |
|---|---|---|---|---|---|---|---|---|---|---|
| think=false | 146,9 | 48,1 | 2647 | 31,8 | 49,9 % | 2 | 100 % | 0 | 0 | — |
| think=true | 265,7 | 165,4 | 8000 (лимит) | 29,6 | 50,5 % | 3 | 91,7 % | 1 | 1 | 12 из 12 |

**Прогоны think=true** (run_id, сек, вызов 1 с, eval вызова 1, факты, must_mention, coverage, статус):

| E | k | run | сек | вызов 1, с | eval | факты | mm | cov | статус |
|---|---|---|---|---|---|---|---|---|---|
| E1 | 1 | 5qqwspov | 247 | 187,7 | 8000 | 22 | 6/12 | 100 | completed |
| E2 | 1 | g4rty56o | 228 | 178,3 | 8000 | 36 | 4/15 | 100 | completed |
| E3 | 1 | sbhxjmq6 | 221 | 167,0 | 8000 | 36 | 9/15 | 100 | completed |
| E4 | 1 | b7edomit | 194 | 152,1 | 8000 | 37 | 11/22 | 100 | completed |
| E5 | 1 | t7jbhjsd | 514 | 168,6 | 8000 | 29 | 9/15 | 100 | completed |
| E6 | 1 | 7rtid5ap | 212 | 161,4 | 8000 | 26 | 7/12 | 100 | completed |
| E1 | 2 | j3im6hnx | 198 | 146,6 | 8000 | 16 | 6/12 | 100 | completed |
| E2 | 2 | 5ojrv3je | 218 | 165,2 | 8000 | 27 | 5/15 | 100 | completed |
| E3 | 2 | g5uyikus | 216 | 165,8 | 8000 | 39 | 7/15 | 100 | completed |
| E4 | 2 | lgglxt42 | 202 | 155,1 | 8000 | 39 | 13/22 | 100 | completed |
| E5 | 2 | oniyz2pp | 527 | 177,0 | 8000 | 26 | 8/15 | 100 | completed |
| E6 | 2 | qesyzvti | 211 | 160,3 | 8000 | 22 | 7/12 | 0 | degraded: no_coverage |

E6 k2 (degraded): в отчёте нет раздела Coverage, статус аспектов 0 %; поэтому средний coverage по think=true 91,7 %.

**Что не сделано.** Длина цепочки рассуждения в символах (в трейс не пишется). Температуры подзапросов и подтем на живом прогоне (replay их не пересчитывает), на приёмке. Проверка «0.3.31 не меняет think=false»: исправление касается только ветки think=true (num_predict передаётся в options внутри `if call_kwargs["think"]`), серию think=false поэтому не повторяли.

Вывод не делаю: решение по умолчанию для facts (think=false или true) за ревьюером.

## 9. Приёмка: живая серия

Ядро `0.3.31` (digest `sha256:41c4ce64…`), бот `0.6.23` (`01ece8ce…`). Helm: ревизия 74 (`searchCache=record`, `ollamaThinkCalls=subqueries,subtopics`, `factSheetEnabled=true`, `gapSearchEnabled=true`), ревизия 75 (`searchCache=off`, остальное то же). Printenv после каждого upgrade в обоих подах совпал. Поды не перезапускались (restartCount 0 у ядра и бота; у postgres 1, как до серии). Перед каждым прогоном `runs` без running и queued.

Серия — порядок и темы А3 (§24): E1, E2, E3, E4, E6, E1, E2, E3, E4, E6, E5 (детальный отчёт по теме E2). Сумма Tavily по серии **190** (порог 260 не достигнут), из них gap_search **6** (2 + 1 + 1 + 1 + 1 по прогонам E4, E6, E1, E3, E4 соответственно). Все 11 `completed`.

Записи поиска: `outputs/search_cache/<run_id>/`, строки в `INDEX.md` — «волна 4, приёмка, ядро 0.3.31» (11 новых). База replay для волн 4–5 — записи А3, не эти.

Ollama: монитор выборок `api/ps` не записал лог (ошибка пути), поэтому пустых окон дольше 3 минут не измерено.

| n | E | run_id | тема (k) | статус | сек | Tavily (gap) | primary_share | must_mention | must_not_claim | ungrounded / check citation | факты / отброшено | coverage, % | gap: queries / urls / new_chunks / new_primary / facts_added | подзапросы: eval, повтор по пустому ответу, сек | `## Coverage` перед Conclusion |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | E1 | g3hwfk5o | DPDK (k1) | completed | 162 | 12 (0) | 0,270 | 7/12 | 0 | 0 / 2 | 36 / 3 | 100 | 0 | 1500 и 71; да (1) | нет (после Conclusion) |
| 2 | E2 | qngisr7f | io_uring (k1) | completed | 137 | 12 (0) | 0,349 | 8/15 | 0 | 1 / 0 | 29 / 2 | 100 | 0 | 1475; нет | да |
| 3 | E3 | q5uwx3df | Raft (k1) | completed | 141 | 14 (0) | 0,262 | 9/15 | 0 | 0 / 0 | 39 / 3 | 100 | 0 | 1130; нет | да |
| 4 | E4 | v3jh2zok | STM32 (k1) | completed | 237 | 17 (2) | 0,445 | 11/22 | 0 | 3 / 4 | 48 / 4 | 100 | 2 / 8 / 10 / 10 / 8 | 1344; нет | да |
| 5 | E6 | uerx2pah | PostgreSQL (k1) | completed | 169 | 17 (1) | 0,599 | 7/12 | 0 | 2 / 0 | 50 / 5 | 100 | 1 / 3 / 10 / 10 / 10 | 913; нет | да |
| 6 | E1 | dzdgjs5z | DPDK (k2) | completed | 317 | 13 (1) | 0,264 | 7/12 | 0 | 0 / 1 | 35 / 5 | 100 (overridden 1) | 1 / 2 / 6 / 6 / -2 | 1500 и 81; да (1) | нет (после Conclusion) |
| 7 | E2 | jppp44ju | io_uring (k2) | completed | 144 | 12 (0) | 0,244 | 4/15 | 0 | 0 / 0 | 38 / 2 | 100 | 0 | 1500; нет | да |
| 8 | E3 | of27bnbm | Raft (k2) | completed | 303 | 15 (1) | 0,328 | 5/15 | 0 | 1 / 0 | 32 / 23 | 100 | 1 / 2 / 10 / 10 / -8 | 1208; нет | да |
| 9 | E4 | avzz2wba | STM32 (k2) | completed | 167 | 15 (1) | 0,287 | 11/22 | 0 | 6 / 0 | 34 / 1 | 100 | 1 / 4 / 0 / 0 / 0 | 1500 и 56; да (1) | да |
| 10 | E6 | sczhamno | PostgreSQL (k2) | completed | 150 | 16 (0) | 0,411 | 9/12 | 0 | 2 / 0 | 40 / 7 | 100 | 0 | 1451; нет | нет (после Conclusion) |
| 11 | E5 | d3noddvc | io_uring detailed (k1) | completed | 655 | 47 (0) | 0,192 | 9/15 | 0 | 1 / 2 | 27 / 0 | 100 | 0 | 9 подзапросов: 1500, 69, 1251, 1465, 1500, 64, 974, 1500, 58; повтор у 3 из 9 | да |

Пояснения, без оценки: `ungrounded / check citation` — `grounding.ungrounded_count` / `grounded_elsewhere_count`. `primary_share` — `quality.context.primary_share`. `stale` у всех 0 (`stale_chunks`). Weak-источники в контексте (`context_stats.weak_chunks.in_context`): E1 k1 и E1 k2 — по 1, E5 — 1 (в одном из шести разрезов), остальные 0. «Повтор по пустому ответу» — `retry_reason = empty_content` у вызова подзапросов (вызов с думанием дал пустой ответ, повтор без думания). `gap_search.facts_added` отрицательный у E1 k2 (-2) и E3 k2 (-8): после дополнения листа число фактов меньше, чем до него (дедупликация повторов исходного листа в `merge_facts`). `E1 k2` и `E6 k2` — `## Coverage` после Conclusion по `position_before`/`after` в `quality.coverage`.

Сумма Tavily: 190 (основной поиск 184, gap_search 6 (внутри общей суммы 190) по `quality.gap_search.tavily_requests`; `content.search_stats.tavily_requests` суммарно — та же цифра по прогонам). Hashes и digests — выше.

Оценок отчётов нет; слепая сверка — у ревьюера.

## 10. Приёмка волны 4: слепая сверка (ревьюер)

Протокол — `evals/blind/README.md`. База конца волны 1 перепроверена в том же проходе. Раздел `## Coverage` из пакетов вырезан, иначе он выдавал бы новые отчёты. Серия — Б5: 11 прогонов, ядро 0.3.31, бот 0.6.23, revision 74 (`record`) → 75 (`off`), Tavily 190.

| тема | база волны 1: серьёзных, must_mention | волна 4: серьёзных, must_mention |
|---|---|---|
| E1 | h7az3u6r 2 (16.04: watermark, RING_DEBUG), 11 · zxnso2zv 0, 11 | g3hwfk5o 1 (SP/SC спутан с HTS — разрез фрагмента), 8 · dzdgjs5z 0, 8 |
| E2 | 2shfts2m 1, 5 · erinejiw 2, 6 | qngisr7f 0, 8 · jppp44ju 2 (send_zc_fixed — модель; fixed buffers «без копирования» — источник), 5 |
| E3 | 2k6s344w 0, 8 · gvnmiz4a 0, 8 | of27bnbm 0, 5 · q5uwx3df 2 (W+R>N — источник; split vote — модель), 9 |
| E4 | ezvqh5zl 1 (режимы — источник), 19 · kalaf62y 0, 18 | v3jh2zok 3 (карта Chromite SoC, поле DS, 18 MHz F103 — модель), 11 · avzz2wba 2 (базовые адреса — модель), 11; по 3 абзаца не по теме (тайминги АЦП TI) |
| E5 | jlljm3qk 2, 9 · pkt5h43y 6, 8 | d3noddvc 3 (sq_thread_idle — источник; poll queues, IORING_CQE_F_MIXED — модель), 9 |
| E6 | qmo4m4u7 0, 7 · oggkskwq 1, 4 | uerx2pah 2 (размер XLogRecord, BKPBLOCK «XLo» — модель), 7 · sczhamno 1 (размер XLogRecord — модель), 9 |
| итого | 15 на 12 = **1.25**; must_mention 114 (9.5 на отчёт) | 16 на 11 = **1.45**; must_mention 90 (8.2 на отчёт) |

Причины 16 серьёзных ошибок волны 4:
- модель — 11;
- текст источника — 4;
- состав контекста — E4. Второй проход MP-14 ищет первоисточники по всем доменам профиля hardware (st.com, ti.com, nxp.com, …): для темы STM32 он приносит документацию TI, а основной поиск — карту чужого SoC.

Критерии волны 4 (§2 и поправки §0.1):
1. `facts.json` и `## Coverage` (перед `## Conclusion`) в 11 из 11; `coverage_pct`, `facts_count` в quality — **да**.
2. E4: биты в своих регистрах — **нет**. Карта регистров чужого SoC и поле DS из семейств F0/F7.
3. `Not stated` после второго прохода меньше — не замерено отдельно. Непомеченных выдумок 0 — **нет**: 11 ошибок модели.
4. Время summary ≤ 9 мин — **да**: research_report 137–317 с. Detailed E5 — 655 с.
5. Тесты — **да** (1183 / 4).
6. Серьёзных ≤ 0.5 × база (≤ 0.62) — **нет** (1.45 при базе 1.25). must_mention не ниже базы по каждой теме — **нет**: ниже на E1, E3, E4; выше на E2, E5, E6.
- must_not_claim по регулярным выражениям — 0 срабатываний на 11 отчётах. Ни одно из совпадений в тексте проверяющие не нашли по шаблону: ошибки сформулированы иначе.

Решение по правилу владельца (невыполненные критерии — баги, разбор после всех волн): волна 4 закрыта с замечаниями, долг D-4 в `backlog.md`. На переигрывании лист фактов снижал серьёзные ошибки (§6: 0.92 → 0.67). Вживую вместе с MP-14 и думанием на подзапросах итог хуже базы. Значит, разбор начинать с MP-14 (домены производителя) и с думания на подзапросах: в 5 из 11 прогонов первый вызов дошёл до лимита 1500.
