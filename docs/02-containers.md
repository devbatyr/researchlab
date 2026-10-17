# 2. Схема контейнеров

Развёртываемые единицы и протоколы между ними.

```mermaid
flowchart TB
    owner(["👤 Владелец"])
    tg["Telegram Bot API"]
    tavily["Tavily API"]
    web["Веб-источники"]
    ollama["Ollama · 192.168.1.20:11434<br/>gemma4:12b, qwen3.5:9b,<br/>nomic-embed-text"]

    subgraph NS["namespace researchlab · k3s"]
        bot["<b>telegram-bot</b><br/>Python 3.11 · aiogram 3<br/>UI, запуск прогонов,<br/>раскладка отчётов"]
        gptr["<b>gpt-researcher</b><br/>FastAPI · GPT-Researcher<br/>+ патчи researchlab (1–10)<br/>планирование, поиск, синтез"]
        pg[("<b>postgres</b><br/>PostgreSQL 16<br/>user_prefs, runs")]
    end

    outputs[("outputs/<br/>отчёты, trace, CATALOG.md")]
    mydocs[("my-docs/<br/>документы для RAG")]

    owner <--> tg
    tg <-- "HTTPS long polling" --> bot
    bot -- "WebSocket /ws<br/>start {task, report_type, tone, headers}" --> gptr
    gptr -- "logs / report / path" --> bot
    bot -- "SQL, asyncpg :5432" --> pg
    gptr -- "HTTPS" --> tavily
    gptr -- "HTTP(S)" --> web
    gptr -- "HTTP /api/chat, /api/embed" --> ollama
    bot -- "/status: GET /api/tags" --> ollama

    gptr -- "пишет task_*.md, *.json" --> outputs
    bot -- "переносит в YYYY-MM-DD/…/" --> outputs
    bot -- "сохраняет загрузки" --> mydocs
    gptr -- "читает при source=my_docs" --> mydocs
```

## Контейнеры

| Контейнер | Образ | Роль | Состояние |
|---|---|---|---|
| `telegram-bot` | `localhost:5000/researchlab/telegram-bot:0.6.15` | Интерфейс Telegram, конфигуратор прогона, клиент WebSocket к ядру, проверка результата, раскладка файлов, запись прогонов в БД | В памяти: активная задача и черновик настроек. В БД: настройки и история прогонов |
| `gpt-researcher` | `localhost:5000/researchlab/gpt-researcher:0.3.21` (база `gptresearcher/gpt-researcher@sha256:8e0975…`) | Ядро ресерча: подзапросы, поиск, скрапинг, сжатие контекста эмбеддингами, написание отчёта (только Markdown) | Без состояния, кроме файлов в `outputs/` |
| `postgres` | `localhost:5000/researchlab/postgres:16-alpine` | История прогонов и настройки пользователя | PVC 5 Gi (`local-path`) |

## Протокол бот ↔ ядро (WebSocket)

| Направление | Сообщение | Содержимое |
|---|---|---|
| бот → ядро | `start {json}` | `task`, `report_type`, `report_source`, `tone`, `headers` — профиль: `agent_name`, `agent_role_prompt`, `subquery_guidance`, `report_instructions`, `language` |
| ядро → бот | `{"type":"logs","content":…}` | Ход работы; ключ `content` задаёт этап (`subqueries`, `added_source_url`, `writing_report`…) |
| ядро → бот | `{"type":"report"}` | Поток текста отчёта — бот его **не использует**, читает файл |
| ядро → бот | `{"type":"error"}` | Ошибка ядра → прогон завершается с ошибкой |
| ядро → бот | `{"type":"path","output":{md,json}}` | Последнее сообщение: пути к файлам (только .md и .json) |

Канал профиля — поле `headers`. В апстриме GPT-Researcher оно предназначено для HTTP-заголовков; профиль
доходит до промптов только благодаря патчам ядра.
