# Бэклог

Всё, что не вошло в волны: эксплуатация, чистка, мелочи, находки агентов вне рамок текущей волны. Пункты без
приоритета делаются по ходу, когда трогается соответствующий файл.

## Эксплуатация и наблюдаемость

| ID | Что | Как | Когда |
|---|---|---|---|
| MP-70 | Длительность по стадиям (планирование / поиск / письмо / проверка) в `trace.json` и `runs.quality` | `progress.py` знает стадии — добавить таймстемпы переходов; `runner.py` пишет `stage_durations` | вместе с волной 3 или 4 |
| MP-71 | Проверка перед прогоном: модель на GPU (`ollama ps`), предупреждение о риске обрезки промпта (MP-03) | `health.py`; при модели на CPU — предупреждение в статусе, не блок | после волны 0 |
| MP-73 | Чистка: неиспользуемые обёртки `telegram_bot/{bot,organizer,profiles}.py`; диагностические скрипты `scripts/reproduce_7r36fils_streaming.py`, `scripts/test_gemma4_raft_prompt.py`, `scripts/verify_p23.py`, `scripts/run_baseline_stage5.py`, `scripts/run_final_round_stage5.py` (история в git); `docs/TONES.md` сведён к реализации, матрица — в `USAGE.md` | удалить или перенести в `scripts/archive/` | любая волна |

## Мелочи (бывший P11)

- `%e` в логе `__main__.py` — исправлен; остальное: ClusterIP вместо headless у Postgres; compose публикует 5432 на
  `0.0.0.0`; статусы `ok`/`completed` дублируют друг друга (`RunStatus`).
- `detect_language` в `domain/language.py` больше не используется для выбора языка отчёта — оставить только для
  предупреждения о кириллице в теме или удалить.
- `04-code.md`: `Settings.status_edit_min_interval_s` в коде 30 с.

## Отложено решением владельца

- C8 — по 2+ прогона на каждое сравнение — теперь правило процесса (`plans/README.md`, п. 5).
- Ускорение Detailed-режима — снято: режим заменяется углублениями (MP-50).
- Язык заголовков подтем в detailed — снято вместе с русским путём.

## Находки вне рамок

| Дата | Кто | Что | Куда |
|---|---|---|---|
| 2026-10-15 | рабочий агент | В образе ядра две копии `gpt_researcher`: патченая в `/usr/src/app`, непатченая в site-packages; патченая подхватывается только при запуске из `/usr/src/app` (uvicorn) — любой скрипт/`kubectl exec python` вне этого каталога молча берёт upstream. `prompt_render.py` это проверяет | ядро / эксплуатация |
| 2026-10-15 | рабочий агент | `construct_subtopics` (`utils/llm.py:131`) и `generate_draft_section_titles` получают контекст без бюджета: патчи 7a–7c режут только report/introduction/conclusion; в detailed промпт подтем может уйти за `num_ctx` | MP-03 (D-18), волна 0/1 |
| 2026-10-15 | рабочий агент | В мастер-плане (раздел 1) температура писателя указана 0.25; в коде 0.35 (`report_generation.py:308,323`), 0.25 — только введение/заключение/черновые заголовки; `TEMPERATURE` из env влияет лишь на подтемы и запасной путь подзапросов (`utils/llm.py:118`, `query_processing.py:100`) — для A/B температуры писателя (волна 1) нужен патч | мастер-план, MP-33 |
| 2026-10-15 | рабочий агент | Патч 5d/5e: маркер вставлен с отступом старого текста, строки `messages=subquery_msgs,` в `query_processing.py` смещены на 12 пробелов вместо 16 (валидно внутри скобок, но некрасиво); исправить в `patch_server_utils.py` при следующей правке патчей | волна 1 (патчи) |
| 2026-10-15 | рабочий агент | `make` не установлен на машине разработки; `make lint`/`make test` выполняются командами из Makefile (или `scripts/lint.sh`, `scripts/test.sh`) | эксплуатация |
| 2026-10-15 | рабочий агент | Патч 2b мёртв: `GenericLLMProvider.from_provider` делает `cls(llm)` и не ставит `self.provider`, поэтому `getattr(self, "provider", None) == "ollama"` всегда ложно — `think` в Ollama не передаётся, запасной путь «пустой стрим → ainvoke(think=False)» не срабатывает. К тому же `langchain-ollama 0.2.3` не знает параметра `think`. Проба в образе: ответ «OK.» (3 символа) — `eval_count`=32, т.е. gemma4 рассуждает скрытыми токенами при `OLLAMA_THINK=false`. В трейсе поле `think` будет `null` | ядро, до волны 1 (влияет на время и `num_predict`) |
| 2026-10-15 | рабочий агент | Вызовы LLM мимо трассировки: `backend/chat/chat.py` (`get_llm(...).llm`, чат по отчёту — бот не использует); не вызываются в нашем потоке, но идут через `create_chat_completion` с kind `other`: `summarize_url`, `SourceCurator` (при `CURATE_SOURCES=true`), `choose_agent` (если нет роли), `deep_research`, `multi_agents` | ядро |
| 2026-10-15 | рабочий агент | `scripts/cli_research.py` с хоста не запускается (нет `websockets`/pydantic-settings) и без пароля БД не пишет `runs`; смоук MP-03 запущен внутри пода бота (`kubectl cp` скрипта + `exec`). Для базовых прогонов E1–E6 нужен постоянный способ (образ бота с `scripts/` или `port-forward` с `DATABASE_URL` от владельца) | эксплуатация, шаг 3 |
| 2026-10-15 | рабочий агент | `ruff check scripts/patch_server_utils.py`: 8 × W293 (пробелы в пустых строках внутри строк-якорей — они должны совпадать с upstream); `make lint` скрипты не проверяет | чистка |
| 2026-10-15 | рабочий агент | `scripts/cli_research.py`: `RunRecord(request=req)` получает dataclass вместо dict → `create_run` падает («ResearchRequest is not JSON serializable»), строка в `runs` не создаётся, `update_run` ничего не обновляет. CLI-прогоны не пишут в `runs` (смоук 7rqnwvhf: в БД 0 строк). Правка — `dataclasses.asdict(req)`; нужна до базовых прогонов E1–E6 | scripts, шаг 3 |
