# 🔬 Local Autonomous Research Lab

Полностью автономный локальный стек для глубокого веб-исследования и генерации структурированных аналитических отчетов без внешних облачных API и платных подписок.

---

## 🏛 Архитектура

```mermaid
flowchart LR
    subgraph Host["Хост-оркестратор (OptiPlex)"]
        UI["Пользователь (Браузер)"] -->|:8000| GPTR["GPT-Researcher"]
        GPTR -->|JSON Search :8080| SX["SearXNG (Мета-поисковик)"]
        GPTR -->|Сохранение отчетов| OUT["./outputs/ (Markdown / PDF / DOCX)"]
    end

    subgraph GPU["GPU-сервер (192.168.1.20:11434)"]
        SX -.->|Веб-выдача| GPTR
        GPTR -->|Fast LLM (qwen3.5:9b)| OLLAMA["Ollama Server"]
        GPTR -->|Smart/Strategic LLM (deepseek-r1:14b)| OLLAMA
        GPTR -->|Embeddings (nomic-embed-text)| OLLAMA
    end
```

### Роли компонентов:
1. **GPT-Researcher (`gptresearcher/gpt-researcher`)**:
   - Автономный мульти-агентный фреймворк для исследований.
   - Планирует подтемы, запрашивает SearXNG, парсит веб-страницы, агрегирует и векторизует контент, генерирует финальный отчет со ссылками на первоисточники.
   - Web UI доступен на `http://localhost:8000`.

2. **SearXNG (`searxng/searxng`)**:
   - Приватный мета-поисковик. Объединяет выдачу Google, DuckDuckGo, Bing, Wikipedia, GitHub без трекеров и капч.
   - Настроен на выдачу в формате `json` и отключен внутренний limiter для быстрых запросов от GPT-Researcher.

3. **Ollama GPU-сервер (`192.168.1.20:11434`)**:
   - **Smart / Strategic LLM:** `deepseek-r1:14b` — глубокие рассуждения, сложный синтез фактов и написание отчета.
   - **Fast LLM:** `qwen3.5:9b` — быстрое составление поисковых запросов, сжатие веб-страниц, фильтрация шума.
   - **Embedding:** `nomic-embed-text` — локальная семантическая векторизация фрагментов текста.

---

## 📁 Структура проекта

```text
researchlab/
├── docker-compose.yml       # Конфигурация контейнеров SearXNG и GPT-Researcher
├── .env                     # Параметры подключения к Ollama и настройки моделей
├── .env.example             # Пример конфигурационного файла
├── searxng/
│   └── settings.yml         # Конфигурация SearXNG (форматы json/html, движки)
├── outputs/                 # Сохраненные сгенерированные отчеты
├── my-docs/                 # Локальные документы для анализа (RAG)
└── scripts/
    ├── start.sh             # Универсальный запуск стека
    ├── stop.sh              # Остановка стека
    └── test_stack.sh        # Диагностика подключения к Ollama, SearXNG и Docker
```

---

## 🚀 Быстрый старт

### 1. Проверка соединений и моделей
Запустите диагностический скрипт:
```bash
./scripts/test_stack.sh
```
Скрипт проверяет доступность GPU-сервера `192.168.1.20:11434`, наличие моделей `deepseek-r1:14b`, `qwen3.5:9b`, `nomic-embed-text`, а также локальные порты.

### 2. Запуск стека

Скрипт автоматически использует `docker compose`, а при его отсутствии запускает контейнеры напрямую через Docker:
```bash
./scripts/start.sh
```

Или через `docker compose` (если установлен плагин `docker-compose-v2`):
```bash
docker compose up -d
```

### 3. Остановка стека
```bash
./scripts/stop.sh
```
или:
```bash
docker compose down
```

---

## 🖥 Использование Web UI

1. Откройте в браузере: **`http://localhost:8000`**
2. Введите тему исследования (например: *"Архитектура современных MoE-моделей в 2025-2026 годах"*).
3. Выберите тип отчета (Summary, Detailed Report, Outline).
4. Запустите генерацию — агент начнет формировать запросы к SearXNG, параллельно анализировать страницы через `qwen3.5:9b` и формировать финальный аналитический отчет через `deepseek-r1:14b`.
5. Готовые отчеты сохраняются в папку `./outputs/`.

---

## ⚙️ Настройки (`.env`)

| Параметр | Значение по умолчанию | Описание |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://192.168.1.20:11434` | Адрес инстанса Ollama на GPU-сервере |
| `FAST_LLM` | `ollama:qwen3.5:9b` | Модель для быстрых вспомогательных задач |
| `SMART_LLM` | `ollama:deepseek-r1:14b` | Модель для финального синтеза и отчета |
| `EMBEDDING_MODEL` | `ollama:nomic-embed-text` | Модель локальных эмбеддингов |
| `RETRIEVER` | `tavily` | Поисковый провайдер (`tavily`, `searx`, `duckduckgo`) |
| `TAVILY_API_KEY` | - | API-ключ для поиска через Tavily API |
| `SEARX_URL` | `http://searxng:8080` | Внутренний URL SearXNG (при `RETRIEVER=searx`) |
| `GPTR_PORT` | `8000` | Внешний веб-порт GPT-Researcher |
| `SEARXNG_PORT` | `8080` | Внешний веб-порт SearXNG (если используется) |
| `TELEGRAM_BOT_TOKEN` | - | Токен Telegram-бота |
| `TELEGRAM_ALLOWED_USER_IDS` | - | Разрешенные ID пользователей в Telegram |

