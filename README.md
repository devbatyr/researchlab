# 🔬 Research Lab

Личный автономный ресерч-сервис. Тема отправляется Telegram-боту; GPT-Researcher ищет источники через Tavily,
синтезирует отчёт локальными моделями Ollama и возвращает его в виде Markdown. Работает в кластере k3s на `voyager`.

Сервис только **собирает и проверяет факты** об изолированных компонентах. Проектирование систем — в
другом проекте.

## Документация

| Схема | О чём |
|---|---|
| [1. Контекст](docs/01-context.md) | Система, пользователь, внешние сервисы |
| [2. Контейнеры](docs/02-containers.md) | Бот, ядро, Postgres; протокол WebSocket |
| [3. Компоненты](docs/03-components.md) | Модули бота; ядро GPT-Researcher и 8 патчей |
| [4. Код](docs/04-code.md) | Классы, функции, схема БД, структура профиля |
| [5. Развёртывание](docs/05-deployment.md) | Узлы, k3s, хранилища, образы, команды |
| [6. Последовательности](docs/06-sequences.md) | Прогон, отмена, перезапуск, ошибки |
| [Состояние и план](docs/ROADMAP.md) | Что сделано, открытые проблемы, следующие этапы |

## Использование

Бот `@batyrresearchbot`, доступ — только ID из `TELEGRAM_ALLOWED_USER_IDS`.
Отчёты генерируются на английском языке (`REPORT_LANGUAGE=english`). Темы рекомендуется формулировать на английском языке (при кириллице конфигуратор выдаёт предупреждение).

1. Отправить тему (желательно на английском).
2. В конфигураторе выбрать профиль, режим (Detailed / Standard / Outline), тон, источник (веб или `my-docs`).
3. «🚀 Начать исследование». Статус обновляется в том же сообщении; в конце — превью и файл отчёта.

Команды: `/profile` (или `/profiles`), `/status`, `/cancel`, `/help`. Документ, отправленный в чат,
сохраняется в `my-docs/` для режима «Мои документы».

| Профиль | Фокус |
|---|---|
| 🏛 Systems & Data Eng | Подсистемы Linux, СУБД, очереди, async-рантаймы: лимиты, отказы |
| 🔌 Hardware & Embedded | МК и радиочипы, шины, регистры, эрраты |
| 🧠 Local AI & Runtimes | Архитектуры моделей, квантование, KV-кэш, рантаймы инференса |
| 🔍 Tech Due Diligence | Аудит оборудования перед покупкой: надёжность, ремонтопригодность |
| 🔬 General Deep | Универсальный строгий ресерч |

Отчёты: `outputs/YYYY-MM-DD/HH-MM_<тема>_<id>/report.md` + `trace.json`, оглавление — `outputs/CATALOG.md`.

## Запуск из терминала

```bash
GPTR_WS_URL=ws://192.168.1.21:30880/ws ./scripts/cli_research.py "Архитектура io_uring в ядре Linux" systems research_report
```

## Развёртывание

Подробно — [docs/05-deployment.md](docs/05-deployment.md).

```bash
docker build -t localhost:5000/researchlab/telegram-bot:<версия> --target prod telegram_bot
docker push localhost:5000/researchlab/telegram-bot:<версия>
docker build -t localhost:5000/researchlab/gpt-researcher:<версия> .
docker push localhost:5000/researchlab/gpt-researcher:<версия>
helm upgrade --install researchlab ./helm/researchlab -n researchlab --create-namespace
```

## Конфигурация

Значения — в `helm/researchlab/values.yaml` (ConfigMap и Secret), для docker-compose — в `.env` (`.env.example`).

| Параметр | Значение | Смысл |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://192.168.1.20:11434` | GPU-сервер с Ollama |
| `FAST_LLM` / `SMART_LLM` / `STRATEGIC_LLM` | `qwen3.5:9b` / `deepseek-r1:14b` / `deepseek-r1:14b` | Модели ядра |
| `EMBEDDING_MODEL` | `ollama:nomic-embed-text` | Эмбеддинги |
| `OLLAMA_NUM_CTX` | `32768` | Окно контекста |
| `PROMPT_CONTEXT_SHARE`, `CHARS_PER_TOKEN` | `0.5`, `3.0` | Бюджет найденного контекста в промпте отчёта |
| `RETRIEVER`, `SCRAPER` | `tavily`, `bs` | Поиск и скрапинг |
| `TOTAL_WORDS`, `MAX_SUBTOPICS` | `2500`, `5` | Объём отчёта, число разделов в detailed |
| `RUN_IDLE_TIMEOUT_S`, `RUN_TOTAL_TIMEOUT_S` | `1800`, `14400` | Тайм-ауты прогона |
| `MAX_CONCURRENT_RUNS`, `MIN_REPORT_CHARS` | `1`, `500` | Прогонов одновременно; минимальная длина отчёта |
| `TELEGRAM_BOT_TOKEN`, `TAVILY_API_KEY` | Secret | Ключи |
| `TELEGRAM_ALLOWED_USER_IDS` | `212469653` | Пусто — доступ закрыт всем |
| `DATABASE_URL` | Secret `researchlab-postgres-secret` | Создаётся чартом |

## Разработка

```bash
make lint    # ruff + mypy в образе стадии test
make test    # pytest в образе стадии test
```

Структура кода и правила слоёв — [docs/03-components.md](docs/03-components.md).
