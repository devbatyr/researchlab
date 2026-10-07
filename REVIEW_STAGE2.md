# Ревью Этапа 2 (ветка `refactor/stage-2-modules`, коммиты `44750c1`, `cff218f`)

> Дата: 2026-10-07. Проверены: дифф `master...HEAD` (42 файла), код в задеплоенном поде бота (файлы `app/`
> совпадают с HEAD по md5), тесты и линтер внутри пода, реальный разбор env через pydantic-settings.

## Итог

Структура сделана так, как задумано в плане: `config` / `domain` / `services` / `bot`, сервисы не импортируют
aiogram, runner возвращает `RunResult`, профили перенесены без изменений (данные `RESEARCH_PROFILES`
побайтно совпадают с master), тесты есть и проходят (13 passed), mypy чистый, CLI теперь реально запускает прогон.

**Но сливать в master пока нельзя:** есть 1 баг, который роняет бот на старте при обычной конфигурации,
1 регрессия поведения при перезапуске, и приёмка этапа («поведение идентично», «lint зелёный») не выполнена.

---

## Блокеры

### B1. Бот не стартует, если в `TELEGRAM_ALLOWED_USER_IDS` больше одного ID

`app/config.py:16`. Поле типа `Set[int]`. pydantic-settings для «сложных» типов сначала делает
`json.loads` значения из env и падает **до** валидатора `_parse_allowed_user_ids`. Проверено в поде:

```
TELEGRAM_ALLOWED_USER_IDS="111,222"  → SettingsError: error parsing value for field "telegram_allowed_user_ids"
TELEGRAM_ALLOWED_USER_IDS="111"      → {111}          (работает только потому, что "111" — валидный JSON)
UPLOAD_ALLOWED_EXT=".pdf,.md"        → SettingsError
```

Сейчас в кластере один ID, поэтому не заметно. `.env.example` содержит `12345678,98765432` — с ним бот не
поднимется. Тест `test_config_parsing_allowed_user_ids` этого не ловит, потому что передаёт значения
через kwargs, а не через env.

**Исправление** (одно из):
- обновить `pydantic-settings` до ≥ 2.7 и пометить поля `Annotated[Set[int], NoDecode]`;
- либо хранить сырые строки (`telegram_allowed_user_ids_raw: str = Field("", alias="TELEGRAM_ALLOWED_USER_IDS")`)
  и отдавать множество через `@property`/`@computed_field`.

**Тест:** через `monkeypatch.setenv(...)` + `Settings(_env_file=None)` для обоих полей, с одним и с несколькими значениями.

### B2. Регрессия: при перезапуске пода статус прогона «замерзает»

В Этапе 1 `on_shutdown` редактировал статус-сообщение на «⚠️ Бот перезапускается, прогон прерван».
Теперь `runner.shutdown()` (`app/services/runner.py:185-193`) только отменяет задачи, а
`execute_research_flow` при `CANCELLED` и `is_shutting_down=True` выходит без редактирования
(`research.py:188-199`). Итог: пользователь навсегда видит последний шаг прогресса и не знает, что прогон умер.

**Исправление:** в ветке `CANCELLED` при `runner.is_shutting_down` писать «⚠️ Бот перезапускается, прогон
прерван», вместо того чтобы молчать. Это нужно сделать до того, как aiogram закроет сессию бота:
`runner.shutdown()` уже ждёт задачи 5 с, этого достаточно.

### B3. Приёмка Этапа 2 не выполнена

| Критерий из FIX_PLAN | Факт |
|---|---|
| Поведение идентично Этапу 1 | Нет: B2; команда `/profile` переименована в `/profiles` (см. M1) |
| `make lint test` зелёный | `ruff check app` → **11 ошибок** (порядок импортов, неиспользуемые импорты, напр. `escape_html` в `texts.py`). mypy — ок, тесты — ок |
| Ручные сценарии повторены | После деплоя в 17:17 в `outputs/` нет ни одного нового прогона — ни одного прогона через Telegram на новом коде |

---

## Перенесённые с Этапа 1 (так и не исправлены)

### S1. Гонка при двойном нажатии «🚀 Начать» осталась

`research.py:67-83`. Между `runner.is_running()` и `runner.register_placeholder()` по-прежнему стоит
`await callback.message.edit_reply_markup(...)`. Два параллельных колбэка оба проходят проверку.

**Исправление:** `register_placeholder` сразу после проверки, до первого `await`. Лучше — атомарный метод
`runner.try_reserve(user_id) -> bool`.

### S2. «Важные» события статуса определяются по тексту, в котором есть тема пользователя

`progress_view.py:5-10` (`is_milestone_log`) и `progress.py:30-41` (запасное определение этапа по `output`).
Если в теме есть «planning», «writing», «generating», «starting», «scraping», почти каждая строка лога
проходит без троттлинга → лишние `edit_message_text` → 429. Запасное определение этапа по тексту к тому же
может сдвинуть этап по строке, где эти слова пришли из темы.

**Исправление:** обход троттлинга — по смене `snapshot.stage` (было/стало), а не по словам; удалить
запасную ветку по `output` — все ключи `content` уже есть в `STAGE_BY_CONTENT`.

### S3. Файлы-сироты в `outputs/` так и лежат

`task_1791388773_…json`, `task_1791388940_…json` в корне `outputs/`. Удалить вручную.

---

## Средние

### M1. `/profile` → `/profiles` — молчаливая смена команды

Обработчика `/profile` больше нет; сообщение начинается с `/`, поэтому `handle_query` его тоже игнорирует —
бот просто молчит. README (строки 57, 164) по-прежнему говорит про `/profile`.
**Исправление:** зарегистрировать оба варианта: `Command("profile", "profiles")`.

### M2. Сломан shim `telegram_bot/profiles.py`

`from app.domain.profiles import detect_language` → `ImportError` (функция теперь в `app.domain.language`).
Проверено в поде. Приложение его не использует, но shim, который не импортируется, хуже, чем никакой.
**Исправление:** импортировать `detect_language` из `app.domain.language` — или удалить shim'ы
`bot.py`/`profiles.py`/`organizer.py` вместе (CMD уже `python -m app`), поправив `scripts/organize_outputs.py`.

### M3. Тесты и pytest живут в продовом образе

`Dockerfile` копирует `tests/`, `requirements.txt` содержит `pytest`/`pytest-asyncio`. `make test` гоняет
тесты в `researchlab-telegram-bot:latest` — это compose-образ; в k8s крутится
`localhost:5000/researchlab/telegram-bot:0.1.0`, так что тесты могут идти против устаревшего образа.
**Исправление:** `requirements-dev.txt` + multi-stage Dockerfile (стадия `test` с `pytest`, прод без него),
`make test` собирает стадию `test` из текущего кода.

### M4. Тесты прогресса не на реальных trace

План (4.2/2.3) требовал фикстуры из реальных `outputs/*/trace.json`. `test_progress.py` — синтетические
события. Формы `metadata` сейчас совпадают с реальными (проверил на прогоне 16:39), но тест этого не
гарантирует. **Исправление:** скопировать 3 trace (summary, detailed `10-06/17-53`, пустой `10-05/19-27`)
в `tests/fixtures/traces/` и прогонять `apply_event` по ним.

### M5. CLI требует токен Telegram

`get_settings()` → `telegram_bot_token: Field(min_length=1)` → без `TELEGRAM_BOT_TOKEN` CLI падает
с ValidationError, хотя Telegram ему не нужен. Плюс `.env` из корня содержит in-cluster `GPTR_WS_URL`.
**Исправление:** токен проверять в `app/__main__.py`, а не в схеме (`str = ""`), либо отдельный
`CliSettings`. В README — пример запуска CLI через NodePort: `GPTR_WS_URL=ws://192.168.1.21:30880/ws`.

### M6. `ProgressSnapshot` считается, но не показывается

Счётчики подзапросов, источников и разделов собираются, но `format_progress_message` выводит только
заголовок этапа и последнюю строку лога. Для Этапа 2 это допустимо (UI — Этап 4), но имейте в виду:
`next_section` на `writing_report` даёт `subtopics_done=1` при `subtopics_total=0` в summary-режиме —
при выводе «раздел 1/0» в Этапе 4 это всплывёт.

---

## Мелкие

- `runner.run_task` в `finally` снимает задачу из `active_tasks` до того, как `execute_research_flow`
  отправит файлы — пользователь может запустить новый прогон, пока старые файлы ещё отправляются.
  Снимать в `execute_research_flow` после доставки.
- `research.py:217` — редактирование «✅ Исследование завершено!» не в `try`: если упадёт, файлы не отправятся,
  а исключение задачи никто не заберёт.
- `gptr_client.py:87-91` — ошибки колбэка прогресса глушатся на уровне `debug`; поднять до `warning`.
- `TelegramRetryAfter` спит внутри колбэка прогресса, т.е. внутри цикла чтения сокета (было и раньше).
- `ws.recv` с `ConnectionClosed.reason` — DeprecationWarning websockets 13.1 (виден в выводе тестов);
  достаточно `cc.rcvd`.
- Тег образа всё ещё `0.1.0`, а версия в `pyproject.toml` — `0.2.0`; деплой Этапа 2 прошёл
  `kubectl rollout restart` без новой ревизии Helm. Пора на тег `<version>-<git sha>`.

---

## Примечание к проверке

Чтобы прогнать `ruff`/`mypy`, ревьюер установил их через `pip install` прямо в работающий под бота
(`researchlab-telegram-bot-77c887fb9d-lvv9k`). На работу бота это не влияет и исчезнет при следующем
перезапуске пода; при желании — `kubectl -n researchlab rollout restart deploy/researchlab-telegram-bot`.

---

## Что сделать до слияния

1. **B1** — разбор списков из env + тест через env.
2. **B2** — сообщение о перезапуске.
3. **S1, S2** — резервирование до `await`; троттлинг по смене этапа.
4. **M1, M2** — алиас `/profile`, починить или удалить shim'ы.
5. `ruff check --fix app` → `make lint test` зелёный.
6. Один summary-прогон через Telegram на новом образе + `/cancel` во время сбора + рестарт пода во время
   прогона (проверка B2).
7. S3 — удалить сирот из `outputs/`.

M3–M6 и мелкие — можно первым коммитом Этапа 3.
