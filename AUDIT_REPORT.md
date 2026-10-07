# Аудит Local Autonomous Research Lab — 2026-10-07

> Ревизия: `ff3de81` (master, чистое дерево). Изучены вся кодовая база (~2.8k строк), история из 6 коммитов
> и **17 реальных прогонов в `outputs/`** (trace.json + report.md) — значительная часть выводов ниже
> подтверждена этими данными, а не только чтением кода.
>
> Изменений в код не вносилось. Раздел 6 — предложения на согласование.

---

## 0. TL;DR

**Что хорошо.** Проект за 3 дня прошёл путь от «запустить GPT-Researcher с SearXNG» до осмысленной
доменной системы: 5 калиброванных профилей, двуязычные инструкции, внедрение роли/стратегии поиска/правил
отчёта в 4 точки пайплайна GPTR (планирование подзапросов → план → написание → подтемы), Helm-чарт.
Бот уже имеет inline-конфигуратор, throttled-статус и раскладку артефактов по папкам.

**Где главный долг (по убыванию опасности):**

1. **Хрупкая интеграция с апстримом.** Образ `gptresearcher/gpt-researcher:latest` не закреплён, а 8 патчей
   применяются через `str.replace` и при несовпадении только печатают `Warning` — сборка проходит, а вся
   система профилей молча отключается.
2. **Баг усечения промпта**: инструкции профиля дописываются *в конец* промпта, а затем промпт режется до
   100 000 символов — на тяжёлых прогонах правила профиля отрезаются первыми.
3. **Бот сообщает «✅ Исследование завершено» при провале**: пустой отчёт (подтверждено прогоном
   `2026-10-05/19-27`, отчёт 0 символов за 1 секунду), обрыв сокета без сообщения `path` и т.п.
4. **«Выжимка отчёта» в Telegram — это не отчёт**, а последний стрим-чанк типа `report`.
5. **HTML-инъекция в UI**: тема запроса и текст исключений вставляются в `parse_mode="HTML"` без
   экранирования — запрос вида `a < b` или `std::vector<int>` роняет обработчик.
6. **Нет тайм-аутов и очереди**: зависший бэкенд держит задачу пользователя вечно; два пользователя
   одновременно делят один GPU и могут «украсть» друг у друга файлы отчётов (organizer).
7. **Утечка CJK-символов** (китайские иероглифы) в 6 из 8 последних отчётов, несмотря на правило «только
   русский». Заголовки подтем в detailed-режиме — на английском при русском запросе.

---

## 1. Ретроспектива и траектория разработки

### 1.1 Хронология

| Коммит | Дата | Что произошло | Какую боль закрывало |
|---|---|---|---|
| `51690ba` initial | 10-05 15:10 | GPTR + SearXNG + скрипты start/stop/test, `searxng/settings.yml` | Базовый стек |
| `4365cb5` telegram | 10-05 18:02 | Бот на aiogram 3, WS-клиент к GPTR, organizer | Доступ с телефона |
| `723f941` tavily | 10-05 19:51 | Переход на Tavily, SearXNG удалён из compose | Нестабильность/качество SearXNG, связность контейнеров |
| `e05773a` profiles | 10-06 18:08 | 5 профилей, автоопределение языка, `detailed_report` по умолчанию, `--ws-ping-timeout 600`, 7 патчей GPTR | Общие «водянистые» отчёты, обрывы WS при долгих LLM-вызовах, `File name too long` на кириллице |
| `d9c2b94` helm | 10-06 | Helm-чарт (hostPath, NodePort) | Деплой в k8s |
| `ff3de81` anti-topology | 10-07 13:02 | Двухзвенный пайплайн, запрет синтеза топологий во всех профилях + патч генерации подтем | Галлюцинации архитектур (см. прогон `10-07/12-37`) |

### 1.2 Что показывают реальные прогоны (`outputs/`)

| Прогон | Длительность | Объём | Наблюдение |
|---|---|---|---|
| `10-05/15-34` DeepSeek | — | 0 | Пустой trace, папка создана — тихий сбой |
| `10-05/18-02` «можно нарисовать схему системы» | 2 мин | 8.7k | Именно такие запросы породили anti-topology |
| `10-05/18-16 … 19-49` Rust MQTT ×5 | 1.5–8 мин | 6–10k | Итерации над одним запросом = борьба с качеством |
| `10-05/19-27` Rust MQTT | **28 с** | **0** | `writing_report`→`report_written` за 1 с, отчёт пустой. Бот отрапортовал успех |
| `10-06/17-53` CC1101 (detailed) | **2 ч 01 мин** | 54k | Единственный реальный detailed-прогон. 8 подтем по 7–20 мин; подзапросы почти одинаковые → избыточность; **заголовки подтем на английском**; 38 CJK-символов |
| `10-06/18-51`, `10-07/12-37` | 8–10 мин | 4.5–5.4k | Прошли по пути `research_report` (нет событий `subtopics`), хотя default — detailed. Нужно проверить, что выбирал пользователь |
| `10-07/12-37` Log Ingestion 50k RPS | 7.5 мин | 4.5k | Запрос пользователя **сам требует топологию** («Разбей систему на слои…»); в отчёте — синтезированная архитектура и `可靠性` |

Узкое место по времени — **написание** (`writing_report`): 5–20 мин на один раздел у `deepseek-r1:14b`
(reasoning-токены). Сбор источников занимает 1–3 мин. Это важно для дизайна прогресс-бара и тайм-аутов.

### 1.3 От чего ушли → к чему пришли

| Было | Стало | Оценка |
|---|---|---|
| SearXNG в docker, проблемы связности, `searxng/` в репо | Tavily API | ✅ Но в `start.sh` и `bot.py /status` остались ветки SearXNG; `start.sh` монтирует удалённую папку `searxng/` |
| Один общий промпт, галлюцинации архитектур | Профили: роль → стратегия подзапросов → правила отчёта → правила подтем (4 уровня) | ✅ Сильная идея. ⚠️ Реализация через monkey-patch апстрима |
| Обрывы WS при долгих вызовах | `--ws-ping-timeout 600`, `ping_interval=None` на клиенте | ⚠️ Лечит симптом; при реальном зависании бот ждёт бесконечно |
| `File name too long` на кириллице | Патч `server_utils.py` с лимитом 160 байт | ✅ |
| Английские отчёты на русские запросы | `detect_language` + `headers.language` | ⚠️ Подтемы detailed-режима всё ещё на английском, CJK-утечки |

### 1.4 SRP: ресерчер vs агенты-потребители

**Сильные стороны:** граница сформулирована явно и продублирована на всех уровнях (role prompt,
subquery guidance, report instructions, subtopic planning).

**Проблемы:**

1. **Downstream-агента нет, контракта передачи тоже.** Ресерчер «готовит факты для Architecture Agent»,
   но выход — свободный markdown в APA. Для машинного потребителя нужен структурированный артефакт:
   `facts.json` (component, metric, value, conditions, source_url, evidence_type, confidence) +
   `gaps.json` («публичных бенчмарков нет»). Иначе следующий агент снова парсит прозу.
2. **Пользователь сам нарушает границу** (прогон `10-07/12-37`). Сейчас промпт и запрос тянут модель в
   разные стороны — результат непредсказуем. Нужен pre-flight: детектор «запрос требует дизайна» →
   в UI: *«Запрос просит топологию. Ресерчер соберёт лимиты компонентов (Netty, Kafka, …); проектирование —
   отдельный этап. [Продолжить как ресерч] [Переформулировать]»*.
3. **«Универсальные» правила не универсальны.** `UNIVERSAL_ENGINEERING_RULES_*` содержат Kafka, Edge Layer,
   MQTT, `ulimit`, `tcp_rmem`, «50 000 подключений» — и всё это уходит в профили Hardware и Due Diligence
   (аудит 3D-принтера с декомпозицией `sysctl fs.file-max`). Нужно разделить: по-настоящему общие правила
   (язык, no false balance, absence of evidence, no fluff) + доменные блоки в профилях.
4. **Противоречие внутри RU-правил:** п.1 запрещает «рисовать схемы связей», п.7 велит «сразу переходи к
   … архитектурным схемам» (`profiles.py:61`). EN-версия этого противоречия не имеет.
5. **Дублирование логики языка — 4 реализации** (`profiles.detect_language`, патчи `agent.py`,
   `report_generation.py` ×3). Патчи intro/conclusion принудительно ставят `russian` при кириллице,
   игнорируя `headers.language`.
6. **«as of 2026» захардкожено** в 5 role-промптах — устареет; передавать текущую дату из бота.
7. **Канал передачи профиля — поле `headers`**, предназначенное для HTTP-заголовков. Работает, но это
   неявный протокол поверх чужого API, который держится только на патчах.

---

## 2. Технический аудит

### 2.1 Асинхронность и управление состоянием

| # | Находка | Где | Последствие |
|---|---|---|---|
| A1 | Нет тайм-аута на `async for message in ws` — ни idle, ни общего | `bot.py:591-637` | Повис GPTR/Ollama → задача висит вечно, пользователь заблокирован (`active_tasks`) до рестарта |
| A2 | Нет глобального лимита параллельных прогонов | `bot.py:535` | 2+ пользователя → конкуренция за один GPU, кратное замедление, риск OOM в Ollama |
| A3 | `/cancel` закрывает сокет, но серверная задача GPTR может продолжать до следующей отправки в сокет | `bot.py:328-333` | GPU занят «мёртвым» прогоном (проверить на закреплённой версии GPTR) |
| A4 | Состояние только в памяти (`user_configs`, `active_tasks`, `MemoryStorage`) | `bot.py:60-61,164` | Рестарт контейнера = потеря настроек и «осиротевшие» прогоны без уведомления |
| A5 | Синхронный FS-код в event loop (`organize_research_task`, `os.listdir` в `/status`) | `bot.py:304,656` | Незначительно сейчас, растёт с каталогом. Вынести в `asyncio.to_thread` |
| A6 | `main()` без токена спит вечно | `bot.py:728-731` | Мисконфиг маскируется «здоровым» контейнером. Нужен fail-fast |
| A7 | Бот сам по себе event loop не блокирует — LLM в другом контейнере | — | ✅ Зависаний UI из-за Ollama нет; есть только «вечные» задачи (A1) |

### 2.2 Обработка сбоев

| Сценарий | Что происходит сейчас | Как должно быть |
|---|---|---|
| Пустой ответ LLM | Отчёт 0 байт, бот пишет «✅ завершено», шлёт пустые файлы (подтверждено `10-05/19-27`) | Валидация: `len(report) < N` → статус «❌ Модель вернула пустой отчёт», кнопка «Повторить» |
| Сокет закрыт без `path` | Цикл выходит штатно → «✅ завершено» → organizer берёт **любые** файлы за 5 мин | Нет `path` = ошибка; никаких fallback-сканов |
| Сообщение `type: error` от GPTR | Игнорируется | Показать пользователю, завершить прогон |
| Tavily 4xx/5xx, исчерпан лимит | Ошибки внутри GPTR, бот видит лишь логи; может получиться отчёт без источников | Считать `added_source_url`; 0 источников → предупреждение до этапа синтеза |
| Markdown превью не парсится | `parse_mode="Markdown"`, но в тексте HTML-теги `<b>`, `<i>` → почти всегда fallback в plain | Конвертация MD → Telegram-HTML + экранирование + fallback |
| Тема с `<`, `>`, `&` | `TelegramBadRequest` в `handle_query`, исключение не поймано | `html.escape()` везде |
| Текст исключения | `<code>{str(e)}</code>` без экранирования — сломает и сообщение об ошибке | `html.escape`, обрезка до 500 символов |
| Статус > 4096 символов | `edit_message_text` падает, исключение глушится → статус «замирает» | Обрезка `output` лога |
| 429 Flood control | Глушится `except: pass` | Уважать `retry_after`, адаптивный троттлинг |

### 2.3 Корректность и данные

| # | Находка | Где |
|---|---|---|
| D1 | **Превью = последний чанк.** GPTR стримит тип `report` поабзацно (и шлёт тем же типом служебное `selected_images`); `collected_report = data.get("output")` перезаписывает. Видно в `trace.json` прогона `10-07/12-37`: финальный `report`-payload — одна фраза заключения | `bot.py:631-632` |
| D2 | **Усечение срезает инструкции профиля**: `content = prompt + DIRECTIVES; content = content[:100000]` | `patch_server_utils.py:260-266` |
| D3 | 100 000 символов кириллицы ≈ 35–45k токенов > `OLLAMA_NUM_CTX=32768` → Ollama тихо обрезает промпт. Бюджет надо считать в токенах от `num_ctx`, а резать контекст, а не директивы | там же, `.env.example:18` |
| D4 | organizer шаг 2: забирает любые `pdf/docx/md/json` из корня `outputs/`, изменённые за 5 мин → гонка между пользователями; в корне уже лежит осиротевший `task_1791301185_…json` | `organizer.py:96-108` |
| D5 | Коллизия каталогов: одна минута + одна тема → `exist_ok=True`, `shutil.move` перезаписывает | `organizer.py:79-93` |
| D6 | Санитайзер имён съедает точки: `433.92 МГц` → `43392 МГц` (в имени файла) | `organizer.py:74`, патч server_utils |
| D7 | CJK-утечки: 2–38 иероглифов в 6 из 8 последних отчётов. Правило в промпте не работает для qwen/deepseek | постобработка отсутствует |
| D8 | Заголовки подтем detailed-режима на английском при RU-запросе (`generate_subtopics` не получает язык) | патч №8 |
| D9 | Почти одинаковые подзапросы для каждой подтемы в detailed → 2 часа, повторы. Нужна дедупликация/передача уже собранного контекста | GPTR detailed flow |
| D10 | `report_type`: два последних прогона после смены default на detailed шли путём `research_report`. Проверить, что пользователь не переключал, и что `report_type` доходит до сервера | — |

### 2.4 Конфигурация и окружение

**Скрытые дефолты и хардкод:**

| Параметр | Где захардкожено |
|---|---|
| `OLLAMA_BASE_URL=http://192.168.1.20:11434` | `bot.py:237`, `start.sh`, `test_stack.sh`, `values.yaml`, `.env.example` |
| URL GPTR HTTP `http://researchlab-gpt-researcher:8000` | `bot.py:239` — в Helm совпадает с именем сервиса только при release=`researchlab` |
| Список моделей `deepseek-r1:14b`, `qwen3.5:9b`, `nomic-embed-text` | `bot.py:258`, `test_stack.sh` — не читаются из `*_LLM_MODEL` |
| `num_ctx` 32768 | `patch_server_utils.py:30` |
| Лимиты 100 000 / 80 000 символов | `patch_server_utils.py:265,288,310` |
| Троттлинг 3.0 с, превью 3500, `max_size` 50 MB, `close_timeout` 120 | `bot.py` |
| Окно organizer 300 с, длина темы 50 / 6 слов | `organizer.py` |
| `DEFAULT_RESEARCH_PROFILE` в `.env` | **не читается** ботом — `DEFAULT_PROFILE_ID = "systems"` (`profiles.py:305`) |

**Прочее:**

- `pydantic-settings`, `python-dotenv`, `aiofiles` в `requirements.txt` — не используются; `aiohttp`
  используется, но в требованиях отсутствует (приходит транзитивно от aiogram).
- `docker-compose.yml`: `networks.researchlab-net.external: true` — на чистой машине `docker compose up`
  падает, сеть создаётся только в fallback-ветке `start.sh`.
- `start.sh`/`test_stack.sh`: `export $(grep -v '^#' .env | xargs)` ломается на значениях с пробелами и кавычками.
- `start.sh` fallback-ветка запускает SearXNG с монтированием `searxng/` — папка удалена в `723f941`.
- `scripts/organize_outputs.py` — копия `organizer.py` (дублирование `update_catalog`).
- `scripts/cli_research.py` — ничего не запускает, только проверяет доступность.
- `/status` при каждом вызове делает платный Tavily-поиск.
- Dockerfile GPTR: `FROM …:latest` + непиннутые `pip install`. Helm: `tag: latest`, `pullPolicy: Always`.

### 2.5 Безопасность

| # | Находка | Приоритет |
|---|---|---|
| S1 | Пустой `TELEGRAM_ALLOWED_USER_IDS` = доступ для всех (`bot.py:159-160`) → любой может грузить ваш GPU и тратить Tavily-кредиты | P0 |
| S2 | Callback-обработчики не проверяют авторизацию | P0 |
| S3 | `handle_document`: имя файла от пользователя → `os.path.join(MY_DOCS_DIR, filename)` без `basename` (path traversal), без лимита размера/типа | P0 |
| S4 | Stacktrace/текст исключений уходит в чат | P1 |

---

## 3. Редизайн Telegram UI

### 3.1 Принципы

1. **Одно «живое» сообщение на прогон**: конфигуратор → прогресс → итоговая карточка. Чат не засоряется.
2. **Выбор, а не перебор.** Сейчас тон/тип/источник — кнопки-циклы: чтобы попасть на 4-й тон, нужно 3 нажатия
   без видимости вариантов. Заменить на ряды radio-кнопок.
3. **Честный прогресс**: этапы из реальных событий GPTR + счётчики + elapsed. Без вымышленного «фактчекинга».
4. **Каждый прогон адресуем** (`run_id`) — кнопки под результатом работают и через день, и после рестарта.

### 3.2 Экран конфигурации (одно сообщение)

```
🎯 Тема: «Сравни rumqttc и paho-mqtt: память на 50k соединений»

Профиль
[🏛 Systems ✓] [🔌 Hardware] [🧠 Local AI]
[🔍 Due Diligence] [🔬 General]

Тон
[🔬 Analytical ✓] [⚖️ Objective] [🛡 Critical] [💡 Explanatory]

Глубина
[⚡ Summary ~10 мин] [📚 Detailed ~1–2 ч ✓] [📝 Outline]

Источник:  [🌍 Web ✓] [📁 My Docs (3)]

[🚀 Начать]                    [✖ Отмена]
```

- Оценка времени берётся из истории прогонов (медиана по типу отчёта), а не из воздуха.
- Если детектор «запрос требует дизайна» сработал — над кнопкой «Начать» одна строка-предупреждение.
- Профиль/тон/глубина запоминаются как пользовательские дефолты (SQLite).
- `CallbackData`-фабрика aiogram вместо разбора строк: `Cfg(field="tone", value="Critical")`.

### 3.3 Live Status

Маппинг составлен **по фактическим ключам `content`** из trace-файлов:

| Этап | События GPTR (`type=logs`, `content=…`) | Что показываем |
|---|---|---|
| `[1/4] Планирование` | `starting_research`, `agent_generated`, `planning_research`, `subqueries` | агент, число подзапросов |
| `[2/4] Сбор источников` | `running_subquery_research`, `researching`, `scraping_*`, `fetching_query_content`, `added_source_url` | подзапрос i/N, найдено N страниц |
| `[3/4] Синтез отчёта` | `research_step_finalized`, `generating_subtopics`, `subtopics_generated`, `writing_report`, `generating_draft_sections`, `writing_introduction`, `writing_conclusion`, `report_written` | для detailed: раздел k/M и его название |
| `[4/4] Оформление` | `path` + organizer + отправка | — |

Неизвестные ключи → этап не меняется, последняя строка лога показывается мелким текстом (forward-compat).

```
🔬 Исследование · Systems · Analytical · Detailed
«Сравни rumqttc и paho-mqtt…»

✅ [1/4] Планирование — 5 подзапросов
✅ [2/4] Сбор источников — 25 страниц
⏳ [3/4] Синтез отчёта — раздел 3/8 «Модель памяти rumqttc»
▫️ [4/4] Оформление

▰▰▰▰▰▰▱▱▱▱  ⏱ 38:12
ℹ️ Синтез — самый долгий этап (5–20 мин на раздел)

[🛑 Остановить]
```

- Редактирование не чаще раза в 4 с **и только если текст изменился**; таймер обновляется фоновым тикером
  раз в 30 с, чтобы в долгом синтезе (нет событий 10+ мин) было видно, что процесс жив.
- Когда idle > 50% лимита — строка «⚠️ Нет событий от ядра N мин».
- На ошибке то же сообщение превращается в карточку ошибки с кнопкой «Повторить».

### 3.4 Доставка артефактов

```
✅ Готово за 1:58:40 · 25 источников · 54 800 символов

<краткая выжимка: секция «Заключение» или первые абзацы,
 MD → Telegram-HTML, ≤ 3500 символов, обрезка по границе абзаца>

[📄 Markdown] [📕 PDF] [📝 DOCX]
[🛡 Повторить с Critical] [🎯 Другой профиль]
[📂 Источники (25)]
```

Правила:
- Отчёт ≤ ~3500 символов → целиком в чате (разбивка по абзацам ≤ 4096) + `.md` файлом.
- Больше → выжимка + `.md` сразу; PDF/DOCX — по кнопке (меньше шума).
- Выжимка **без доп. LLM-вызова**: секция `## Заключение|Conclusion|Выводы`, иначе первые абзацы после H1.
- MD→HTML: готовый конвертер (кандидаты: `chatgpt-md-converter`, `telegramify-markdown` для MarkdownV2 — выбрать при реализации) + fallback на plain text.
- Таблицы в Telegram не рендерятся → в выжимке заменять на «📊 таблица в файле».
- `Повторить с Critical`: берёт `ResearchRequest` по `run_id`, меняет тон, ставит в очередь.
- `Источники`: список URL из событий `added_source_url` (уже есть в trace).
- Пустой/подозрительно короткий отчёт или CJK > порога → не «✅», а «⚠️ Отчёт сгенерирован с проблемами: …».

### 3.5 Прочее

- `/history` — последние 10 прогонов из run store, кнопки «Открыть»/«Повторить».
- `/queue` — позиция в очереди при занятом GPU («Вы 2-й, ~15 мин»).
- `/status` — без платного Tavily-запроса (кэш 10 мин или проверка формата ключа), модели из настроек.
- Меню команд через `bot.set_my_commands`.
- Тексты вынести в `texts.py` (сейчас описание профилей дублируется в `cb_menu_profiles` и `profiles.py`).

---

## 4. Здоровье проекта

| Область | Оценка | Комментарий |
|---|---|---|
| Доменная модель / промпт-инжиниринг | 🟢 4/5 | Сильная, осознанная. Минус — доменная утечка «универсальных» правил, противоречие п.1/п.7 |
| Интеграция с GPTR | 🔴 2/5 | Monkey-patch непиннутого `latest` с тихими отказами |
| Надёжность бота | 🔴 2/5 | Ложные «успехи», нет тайм-аутов, HTML-инъекция |
| UX бота | 🟡 3/5 | База есть (inline-конфиг, статус); нет этапов, циклические кнопки, превью сломано |
| Конфигурация | 🟡 2.5/5 | Хардкоды в 5 местах, неиспользуемые зависимости, внешняя сеть compose |
| Безопасность | 🔴 2/5 | Открытый доступ по умолчанию, path traversal |
| Тесты | 🔴 0/5 | Отсутствуют полностью |
| Инфраструктура (Helm) | 🟢 3.5/5 | Аккуратно; `latest` + `Always`, RWO PVC на два деплоймента |

---

## 5. Actionable Roadmap

### P0 — стабильность и корректность (≈1–1.5 дня)

| # | Задача | Файлы | Критерий готовности |
|---|---|---|---|
| P0-1 | Закрепить образ GPTR по digest; патч-скрипт **падает** (`exit 1`), если якорь не найден и патч ещё не применён (идемпотентность через маркер-комментарий) | `Dockerfile`, `patch_server_utils.py` | Обновление апстрима ломает сборку, а не качество |
| P0-2 | Исправить усечение: резать `context` по токен-бюджету от `OLLAMA_NUM_CTX`, директивы не трогать | `patch_server_utils.py` | Директивы всегда в финальном промпте |
| P0-3 | Собирать отчёт из `.md`-файла по `path`, а не из стрим-чанков | `bot.py` | Превью = начало реального отчёта |
| P0-4 | Валидация результата: нет `path` / пустой отчёт / `type:error` → ошибка, не успех | `bot.py` | Прогон `19-27` даёт «❌» |
| P0-5 | `html.escape` для темы, имён, исключений; обрезка статуса до лимита | `bot.py` | Тема `a<b & c>d` работает |
| P0-6 | Idle-тайм-аут (по умолчанию 30 мин) + общий (4 ч), настраиваемые | `bot.py` | Зависший бэкенд → ошибка с понятным текстом |
| P0-7 | Глобальная очередь: `asyncio.Semaphore(MAX_CONCURRENT_RUNS=1)` + позиция в очереди | `bot.py` | Два пользователя не делят GPU |
| P0-8 | organizer: только пути из `path`, каталог по `run_id`, убрать mtime-скан | `organizer.py` | Нет кражи файлов между прогонами |
| P0-9 | Auth: пустой allowlist = отказ всем (+ лог с ID); middleware на messages и callbacks | `bot.py` | Чужой пользователь не может запускать прогоны |
| P0-10 | Загрузка документов: `basename`, whitelist расширений, лимит 20 MB | `bot.py` | — |
| P0-11 | Fail-fast без токена; `aiohttp` в requirements, убрать неиспользуемые зависимости | `bot.py`, `requirements.txt` | — |

### P1 — UX/UI (≈2 дня)

| # | Задача |
|---|---|
| P1-1 | Конфигуратор с radio-рядами (3.2), `CallbackData`-фабрики |
| P1-2 | Live Status с этапами по маппингу (3.3), тикер elapsed, idle-предупреждение |
| P1-3 | Доставка (3.4): выжимка, MD→HTML, сплит, `.md` всегда, PDF/DOCX по кнопкам, sendMediaGroup |
| P1-4 | Run store (SQLite, `aiosqlite`): пользовательские дефолты + прогоны → кнопки «Повторить с Critical», «Другой профиль», `/history` |
| P1-5 | Пост-проверка отчёта: счётчик CJK, длина, язык заголовков → бейдж качества |
| P1-6 | Pre-flight детектор «запрос просит дизайн» + предупреждение в конфигураторе |
| P1-7 | `/status` без Tavily-кредитов, модели из настроек; `set_my_commands`; `/queue` |

### P2 — архитектура и качество (≈2–3 дня)

| # | Задача |
|---|---|
| P2-1 | Типизированные настройки (`pydantic-settings`), см. 6.2 |
| P2-2 | Разделение модулей бота, см. 6.1 |
| P2-3 | Рефакторинг профилей: общие правила vs доменные блоки; убрать противоречие п.1/п.7; дата вместо «as of 2026»; профили → dataclass/pydantic + YAML |
| P2-4 | Единственная функция языка; в патчах — только `headers.language`; язык в генерацию подтем |
| P2-5 | Контракт handoff: `facts.json` / `gaps.json` рядом с отчётом (дополнительный проход fast-LLM с JSON schema) |
| P2-6 | Тесты: progress mapper (на реальных trace из `outputs/` как фикстурах), delivery splitter/converter, organizer, settings; smoke-тест патчей на закреплённом образе |
| P2-7 | Инфраструктура: убрать `external: true` или создавать сеть в `start.sh`; удалить SearXNG-ветки или вернуть SearXNG как профиль compose; убрать `export $(… xargs)`; удалить дубль `scripts/organize_outputs.py`; Helm — теги вместо `latest` |
| P2-8 | Долгосрочно: вместо 8 строковых патчей — тонкий форк/обёртка GPTR (подкласс `GPTResearcher` + свой WS-эндпоинт), где профиль — явный параметр |

---

## 6. Предложения на согласование

### 6.1 Целевая структура бота

```
telegram_bot/
├── app/
│   ├── __main__.py            # сборка Bot/Dispatcher, роутеры, middleware, запуск
│   ├── config.py              # Settings (pydantic-settings) — единственный источник env
│   ├── domain/
│   │   ├── models.py          # ResearchRequest, RunRecord, RunStatus, Stage, ProgressSnapshot
│   │   ├── profiles.py        # профили (данные) + build_profile(lang, date)
│   │   └── language.py        # detect_language — одна реализация
│   ├── services/
│   │   ├── gptr_client.py     # WS-протокол GPTR → типизированные события, тайм-ауты
│   │   ├── progress.py        # события → ProgressSnapshot (чистая функция, тестируемая)
│   │   ├── runner.py          # очередь, семафор, отмена, жизненный цикл прогона
│   │   ├── artifacts.py       # бывший organizer: раскладка по run_id, каталог
│   │   ├── delivery.py        # выжимка, MD→HTML, сплит, отправка файлов
│   │   ├── quality.py         # пустота, CJK, язык заголовков
│   │   ├── health.py          # проверки /status
│   │   └── store.py           # SQLite: prefs + runs
│   └── bot/
│       ├── middlewares/auth.py
│       ├── callbacks.py       # CallbackData-фабрики
│       ├── keyboards.py
│       ├── texts.py
│       ├── progress_view.py   # ProgressSnapshot → текст + троттлинг edit
│       └── handlers/{start,configure,research,documents,status,history}.py
└── tests/
    ├── fixtures/traces/       # копии реальных trace.json
    ├── test_progress.py
    ├── test_delivery.py
    ├── test_artifacts.py
    └── test_config.py
```

Ключевой принцип: **handlers не знают о WebSocket, runner не знает о Telegram.** Runner принимает
`ResearchRequest` и колбэк `on_progress(snapshot)`, возвращает `RunResult`. Это же позволит запускать
прогоны из CLI (`scripts/cli_research.py` сейчас ничего не делает).

### 6.2 `config.py`

```python
from pydantic import Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Telegram
    telegram_bot_token: str
    telegram_allowed_user_ids: set[int] = Field(default_factory=set)

    # Backends
    gptr_ws_url: str = "ws://researchlab-gpt-researcher:8000/ws"
    gptr_http_url: HttpUrl = "http://researchlab-gpt-researcher:8000"
    ollama_base_url: HttpUrl
    ollama_num_ctx: int = 32768
    retriever: str = "tavily"
    tavily_api_key: str | None = None
    fast_llm_model: str
    smart_llm_model: str
    ollama_embedding_model: str = "nomic-embed-text"

    # Paths
    outputs_dir: str = "/app/outputs"
    my_docs_dir: str = "/app/my-docs"

    # Research runtime
    default_research_profile: str = "systems"
    max_concurrent_runs: int = 1
    run_idle_timeout_s: int = 30 * 60
    run_total_timeout_s: int = 4 * 60 * 60
    ws_max_size_mb: int = 50

    # UI
    status_edit_min_interval_s: float = 4.0
    preview_max_chars: int = 3500
    upload_max_mb: int = 20
    upload_allowed_ext: set[str] = {".pdf", ".md", ".txt", ".docx", ".csv"}

    @field_validator("telegram_allowed_user_ids", mode="before")
    @classmethod
    def _parse_ids(cls, v):
        if isinstance(v, str):
            return {int(x) for x in v.split(",") if x.strip().isdigit()}
        return v
```

Пустой `telegram_allowed_user_ids` → бот стартует, но отвечает всем «доступ закрыт» с их ID
(для первичной настройки), и пишет в лог предупреждение.

### 6.3 `services/progress.py` — маппинг событий

```python
STAGE_BY_CONTENT = {
    **dict.fromkeys(["starting_research", "agent_generated", "planning_research", "subqueries"], Stage.PLANNING),
    **dict.fromkeys(["running_subquery_research", "researching", "scraping_urls", "scraping_content",
                     "scraping_images", "scraping_complete", "fetching_query_content", "added_source_url"],
                    Stage.COLLECTING),
    **dict.fromkeys(["research_step_finalized", "generating_subtopics", "subtopics_generated", "writing_report",
                     "generating_draft_sections", "draft_sections_generated", "fetching_relevant_written_content",
                     "writing_introduction", "introduction_written", "writing_conclusion", "conclusion_written",
                     "report_written"], Stage.SYNTHESIS),
}


def apply_event(snap: ProgressSnapshot, ev: dict) -> ProgressSnapshot:
    """Pure: (snapshot, GPTR event) -> new snapshot. Unknown keys keep the stage."""
    content = ev.get("content")
    stage = STAGE_BY_CONTENT.get(content)
    # Stages only move forward: detailed mode re-enters PLANNING per subtopic.
    if stage and stage > snap.stage and not snap.subtopics_total:
        snap = snap.with_stage(stage)
    match content:
        case "subqueries":            snap = snap.with_subqueries(len(ev.get("metadata") or []))
        case "running_subquery_research": snap = snap.next_subquery()
        case "added_source_url":      snap = snap.add_source(ev.get("metadata"))
        case "subtopics_generated":   snap = snap.with_subtopics(ev.get("metadata"))
        case "writing_report":        snap = snap.next_section(ev.get("output", ""))
    return snap.with_last_log(ev.get("output", "")[:300])
```

Тестируется на 17 реальных trace из `outputs/` без сети и Telegram. (Точную форму `metadata` для
`subqueries`/`subtopics_generated` сверить с закреплённой версией GPTR.)

### 6.4 `services/gptr_client.py` — цикл с тайм-аутами и валидацией

```python
async def run(self, req: ResearchRequest, on_event) -> RawResult:
    async with asyncio.timeout(self.s.run_total_timeout_s):
        async with websockets.connect(self.s.gptr_ws_url, max_size=self.s.ws_max_size_mb * 2**20,
                                      ping_interval=None, close_timeout=10) as ws:
            await ws.send("start " + json.dumps(req.to_gptr_payload()))
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), self.s.run_idle_timeout_s)
                except asyncio.TimeoutError:
                    raise BackendStalled(self.s.run_idle_timeout_s)
                except websockets.ConnectionClosed as e:
                    raise BackendDisconnected(e.code, e.reason)
                ev = _parse(raw)
                if ev is None:
                    continue
                if ev["type"] == "error":
                    raise BackendError(ev.get("output"))
                if ev["type"] == "path":
                    return RawResult(paths=ev["output"])   # отчёт читаем из .md, не из чанков
                await on_event(ev)
```

После возврата `quality.check(report_md)` → `RunResult(status=OK|DEGRADED|FAILED, issues=[...])`.

### 6.5 Патч усечения (P0-2)

```diff
-    instructions = headers.get("report_instructions") if isinstance(headers, dict) else None
-    if instructions:
-        content = f"{content}\n\nCRITICAL ENGINEERING & REPORTING DIRECTIVES:\n{instructions}"
-    if not agent_role_prompt and isinstance(headers, dict):
-        agent_role_prompt = headers.get("agent_role_prompt", "")
-    if isinstance(content, str) and len(content) > 100000:
-        content = content[:100000]
+    # Budget is enforced on context BEFORE prompt assembly; directives are never truncated.
+    instructions = headers.get("report_instructions") if isinstance(headers, dict) else None
+    if not agent_role_prompt and isinstance(headers, dict):
+        agent_role_prompt = headers.get("agent_role_prompt", "")
+    if instructions:
+        content = f"{content}\n\nCRITICAL ENGINEERING & REPORTING DIRECTIVES:\n{instructions}"
```

и ранее, до `generate_prompt(...)`:

```python
    # ~3 chars/token for mixed RU/EN; keep 35% of num_ctx for directives + output.
    _max_ctx_chars = int(int(os.environ.get("OLLAMA_NUM_CTX", 32768)) * 0.65 * 3)
    if isinstance(context, str) and len(context) > _max_ctx_chars:
        context = context[:_max_ctx_chars]
```

Коэффициент 3 символа/токен — оценка; при реализации замерить на токенизаторе qwen/deepseek
(или считать через `/api/tokenize`-аналог), вынести в env.

### 6.6 Патч-скрипт: жёсткий отказ (P0-1)

```python
MARKER = "# researchlab-patch:"

def apply(path: str, patch_id: str, old: str, new: str) -> None:
    src = Path(path).read_text(encoding="utf-8")
    if f"{MARKER}{patch_id}" in src:
        return  # already applied
    if old not in src:
        sys.exit(f"FATAL: patch {patch_id}: anchor not found in {path}. Upstream changed — update the patch.")
    Path(path).write_text(src.replace(old, f"{MARKER}{patch_id}\n{new}", 1), encoding="utf-8")
```

```diff
-FROM gptresearcher/gpt-researcher:latest
+# Bump deliberately; the patch script fails the build if anchors drift.
+FROM gptresearcher/gpt-researcher@sha256:<digest-текущего-рабочего-образа>
```

Digest текущего рабочего образа: `docker inspect --format '{{index .RepoDigests 0}}' gptresearcher/gpt-researcher:latest`.

### 6.7 Порядок внедрения

1. **PR 1 (P0, без смены UX):** 6.5, 6.6, P0-3…P0-11 точечно в существующих файлах — минимальный дифф, быстрый выигрыш.
2. **PR 2 (P2-1, P2-2):** перенос в новую структуру без изменения поведения + тесты на progress/artifacts.
3. **PR 3 (P1):** новый UI поверх runner/store.
4. **PR 4 (P2-3…P2-5):** профили, язык, handoff-контракт.

### 6.8 Открытые вопросы к вам

1. **Многопользовательский режим:** бот только для вас или для нескольких человек? От этого зависит
   очередь (P0-7) и приоритет run store.
2. **PDF/DOCX:** нужны ли вообще в чате, или достаточно `.md` + PDF по кнопке?
3. **Запросы с явным дизайном** (как `10-07/12-37`): блокировать, предупреждать или автоматически
   переписывать в «ресерч компонентов»?
4. **Downstream Architecture Agent:** планируется в этом репо? Если да — P2-5 (handoff-контракт) поднять в P1.
5. **SearXNG:** окончательно удаляем все следы или оставляем как fallback-ретривер?
6. **Detailed-режим 2 часа** — приемлемо? Если нет: ограничить `MAX_SUBTOPICS=3–4`, fast-LLM для черновиков
   разделов, дедупликация подзапросов между подтемами.
