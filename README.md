# 🔬 Local Autonomous Research Lab

Автономный локальный стек для глубокого веб-исследования (Deep Research) и генерации структурированных аналитических отчетов без платных подписок. Работает на базе связки **GPT-Researcher**, внешнего **Ollama GPU-сервера** и **Telegram-бота** с поддержкой специализированных инженерных профилей.

---

## 🏛 Архитектура

```mermaid
flowchart TD
    subgraph Telegram["Клиентский интерфейс"]
        TGUser["Пользователь (Telegram)"] <-->|Запросы и Отчёты (MD/PDF/DOCX)| TGBot["Telegram Bot (@batyrresearchbot)"]
        Browser["Пользователь (Web Browser)"] -.->|Web UI :30880| GPTR
    end

    subgraph K8s["Kubernetes Кластер (k3s / Voyager) — namespace: researchlab"]
        TGBot <-->|WebSocket ws://:8000/ws| GPTR["GPT-Researcher Engine"]
        GPTR -->|Сохранение отчетов| HostStorage["HostPath Volume (./outputs, ./my-docs)"]
    end

    subgraph GPU["Внешний AI / GPU-сервер (192.168.1.20:11434)"]
        GPTR -->|Fast LLM (qwen3.5:9b)| OLLAMA["Ollama Server"]
        GPTR -->|Smart/Strategic LLM (deepseek-r1:14b)| OLLAMA
        GPTR -->|Embeddings (nomic-embed-text)| OLLAMA
    end

    subgraph Web["Внешние источники"]
        GPTR -->|Поиск| TAVILY["Tavily Search API"]
        GPTR -->|Скрапинг| INTERNET["Web Sources & Data Sheets"]
    end
```

### Ключевые компоненты:

1. **Telegram-бот (`telegram_bot/`)**:
   - Полнофункциональный интерфейс на базе **Aiogram 3**.
   - Интерактивное меню настройки перед каждым запуском (выбор типа отчёта, тональности, поискового источника).
   - **Автоопределение языка**: если запрос на русском — отчёт генерируется на русском; если на английском — на английском.
   - **Специализированные инженерные профили** с кастомными системными промптами (Hardware, Systems, Local AI, Due Diligence, General).
   - Трансляция статуса исследования в реальном времени через WebSocket.
   - Экспорт и отправка файлов отчёта (`report.md`, `report.pdf`, `report.docx`).
   - Автоматическая организация результатов в структуру `outputs/YYYY-MM-DD/HH-MM_<Тема>/` и обновление общего каталога `CATALOG.md`.

2. **Мультиагентное ядро исследования (`GPT-Researcher`)**:
   - Режим **`detailed_report`** по умолчанию: разбивает тему на подтемы, независимо исследует каждую главу, скрапит релевантные страницы, векторизует контент и компилирует исчерпывающий технический документ (до 20–30 страниц).
   - Пропатчен для корректной работы с кириллицей и длинными не-ASCII именами файлов на файловых системах ext4.

3. **Ollama GPU-сервер (`192.168.1.20:11434`)**:
   - **Smart & Strategic LLM:** `deepseek-r1:14b` — глубокий анализ, математические расчёты, синтез данных и написание глав.
   - **Fast LLM:** `qwen3.5:9b` — быстрое планирование подзапросов, суммаризация веб-страниц, фильтрация шума.
   - **Embeddings:** `nomic-embed-text` — локальная семантическая векторизация и RAG.

---

## 🎯 Доменные профили исследования

Бот поддерживает специализированные профили (вызываются через команду `/profile` или в интерактивном меню перед запуском):

| Профиль | Иконка | Фокус исследования |
|---|:---:|---|
| **Systems & Data Engineering** | ⚙️ | Изолированные подсистемы, ядро Linux, очереди ввода-вывода, `io_uring` vs `epoll`, сетевой стек, overhead системных вызовов, переключение контекста, блокировки очередей (без проектирования топологий). |
| **Hardware & Embedded** | 🔌 | Радиотракты Sub-1GHz (CC1101, SX1262), микроконтроллеры (ESP32-S3), протоколы SPI/I2C, прерывания FIFO (GDO0/GDO2), кварцевые генераторы (26 vs 27 MHz), таблицы регистров (без выдумывания облачных архитектур). |
| **Local AI & Runtimes** | 🧠 | Архитектуры нейросетей (MLA vs GQA, MoE), footprint KV-кэша, расчёт VRAM, квантование (AWQ, GGUF q4/q8), рантаймы llama.cpp, vLLM, Ollama (без синтеза прикладных пайплайнов). |
| **Tech Due Diligence** | 🔍 | Инженерный аудит оборудования перед покупкой, анализ износа механики (CoreXY, экструдеры), ремонтопригодность, вендор-лок и открытость прошивок (Klipper vs Cloud). |
| **General Deep** | 🔬 | Универсальный глубокий научно-инженерный ресерч со строгой академической фактурой и проверкой источников. |

> **Архитектурный принцип (Two-Stage Pipeline):** Агент-исследователь занимается **исключительно** фактчекингом изолированных компонентов, поиском эмпирических лимитов и узких мест. Проектированием целевой топологии, выбором интеграционных связей и C4-диаграммами занимается отдельный внешний Архитектурный Агент.

---

## 📁 Структура проекта

```text
researchlab/
├── helm/researchlab/        # Production Helm-чарт для Kubernetes (k3s)
│   ├── Chart.yaml
│   ├── values.yaml          # Конфигурация подов, ресурсов, volumes и сервисов
│   └── templates/
│       ├── configmap.yaml
│       ├── secret.yaml
│       ├── deployment-gpt-researcher.yaml
│       ├── deployment-telegram-bot.yaml
│       ├── service-gpt-researcher.yaml
│       ├── ingress.yaml
│       └── pvc.yaml
├── telegram_bot/            # Telegram-бот
│   ├── bot.py               # Основная логика бота, FSM, WebSocket-клиент
│   ├── profiles.py          # Доменные профили и промпты для глубокого анализа
│   ├── organizer.py         # Организатор файлов и генератор CATALOG.md
│   ├── requirements.txt
│   └── Dockerfile
├── docker-compose.yml       # Стек для локальной отладки (sandbox mode)
├── Dockerfile               # Образ GPT-Researcher с патчами для кириллицы
├── outputs/                 # Сохраненные отчеты (Markdown / PDF / DOCX / trace)
│   ├── YYYY-MM-DD/
│   └── CATALOG.md           # Автоматически обновляемый каталог всех исследований
├── my-docs/                 # Локальные документы пользователя для RAG-анализа
├── scripts/
│   ├── patch_server_utils.py # Патч gpt-researcher для безопасных имен файлов
│   ├── cli_research.py      # Консольный запуск исследования без бота
│   ├── organize_outputs.py  # Скрипт пересборки каталога отчетов
│   ├── start.sh / stop.sh   # Запуск/остановка локального docker-compose
│   └── test_stack.sh        # Диагностика подключения к GPU-серверу
├── .env                     # Локальные переменные окружения
└── .env.example
```

---

## 🚀 Развёртывание в Kubernetes (Helm)

Проект развёрнут в кластере Kubernetes (k3s) в изолированном namespace `researchlab`.

### 1. Сборка и отправка образов в локальный реестр
```bash
# 1. GPT-Researcher
docker build -t researchlab-gpt-researcher:latest .
docker tag researchlab-gpt-researcher:latest localhost:5000/researchlab/gpt-researcher:latest
docker push localhost:5000/researchlab/gpt-researcher:latest

# 2. Telegram Bot
docker build -t researchlab-telegram-bot:latest ./telegram_bot
docker tag researchlab-telegram-bot:latest localhost:5000/researchlab/telegram-bot:latest
docker push localhost:5000/researchlab/telegram-bot:latest
```

### 2. Установка / Обновление через Helm
```bash
helm upgrade --install researchlab ./helm/researchlab \
  --namespace researchlab \
  --create-namespace
```

### 3. Проверка статуса
```bash
kubectl get pods,svc -n researchlab
```
Пример вывода:
```text
NAME                                              READY   STATUS    RESTARTS   AGE
pod/researchlab-gpt-researcher-76f47cfd77-6nbvm   1/1     Running   0          30m
pod/researchlab-telegram-bot-6d4d9db7fc-cntrx     1/1     Running   0          30m

NAME                                 TYPE       CLUSTER-IP   EXTERNAL-IP   PORT(S)          AGE
service/researchlab-gpt-researcher   NodePort   10.43.4.56   <none>        8000:30880/TCP   30m
```

### 4. Просмотр логов
```bash
# Логи Telegram-бота
kubectl logs -n researchlab deployment/researchlab-telegram-bot -f

# Логи GPT-Researcher
kubectl logs -n researchlab deployment/researchlab-gpt-researcher -f
```

---

## 📱 Использование через Telegram

1. Откройте бота: **`@batyrresearchbot`**.
2. Доступные команды:
   * `/start` — приветствие и текущий статус.
   * `/profile` — выбор профиля по умолчанию (Systems, Hardware, Local AI, Due Diligence, General).
   * `/status` — информация о свободном месте, количестве отчётов и конфигурации.
   * `/help` — краткая справка.
3. Отправьте тему исследования в чат.
4. В появившемся интерактивном меню:
   * Настройте профиль (или оставьте текущий).
   * Выберите режим отчёта: **Detailed Report** (глубокий мульти-агентный), **Basic Report** или **Outline**.
   * Задайте тональность: *Analytical*, *Objective*, *Critical*, *Explanatory*.
   * Нажмите **«Начать исследование»**.
5. Бот будет обновлять прогресс в реальном времени и по завершении пришлёт:
   * Саммари отчёта в чат.
   * Итоговые файлы: `.md`, `.pdf`, `.docx`.

---

## 🛠 Локальный запуск (Docker Compose / Sandbox)

Для тестирования без Kubernetes можно поднять локальный `docker-compose`:

```bash
# Запуск
docker compose up -d

# Остановка
docker compose down
```

> **Важно:** Не запускайте `docker-compose` одновременно с Kubernetes, чтобы избежать дублирования Telegram-бота и конфликтов портов.

### Консольный запуск исследования (CLI)

Для запуска исследований из терминала без участия Telegram-бота используйте `scripts/cli_research.py`. При работе с кластером k3s обращение к ядру GPT-Researcher выполняется напрямую через NodePort `30880`:

```bash
# Запуск через NodePort кластера k3s (без Telegram)
GPTR_WS_URL=ws://192.168.1.21:30880/ws ./scripts/cli_research.py "Архитектура io_uring в ядре Linux" systems detailed_report
```

---

## ⚙️ Конфигурация (`values.yaml` / `.env`)

| Параметр | Значение | Описание |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://192.168.1.20:11434` | Адрес инстанса Ollama на GPU-сервере |
| `FAST_LLM` | `ollama:qwen3.5:9b` | Модель для быстрых вспомогательных задач |
| `SMART_LLM` | `ollama:deepseek-r1:14b` | Модель для финального синтеза и отчёта |
| `STRATEGIC_LLM` | `ollama:deepseek-r1:14b` | Модель стратегического планирования |
| `EMBEDDING_MODEL` | `ollama:nomic-embed-text` | Модель локальных векторных эмбеддингов |
| `OLLAMA_NUM_CTX` | `32768` | Размер контекстного окна LLM |
| `RETRIEVER` | `tavily` | Поисковый провайдер (`tavily`, `searx`, `duckduckgo`) |
| `SCRAPER` | `bs` | Движок скрапинга веб-страниц (BeautifulSoup) |
| `TOTAL_WORDS` | `2500` | Базовый целевой объем слов для отчета |
| `MAX_SUBTOPICS` | `5` | Максимальное число подтем для детального анализа |
| `DEFAULT_RESEARCH_PROFILE` | `systems` | Профиль исследования по умолчанию |
| `PROMPT_CONTEXT_SHARE` | `0.65` | Доля окна контекста для ретривнутых данных (остаток — для директив и вывода) |
| `CHARS_PER_TOKEN` | `3.0` | Оценка коэффициента символов/токен для расчета бюджета |
| `RUN_IDLE_TIMEOUT_S` | `1800` | Idle-таймаут ожидания данных от ядра (сек) |
| `RUN_TOTAL_TIMEOUT_S` | `14400` | Максимальная общая длительность одного исследования (сек) |
| `MAX_CONCURRENT_RUNS` | `1` | Максимальное число одновременных прогонов на GPU (очередь) |
| `MIN_REPORT_CHARS` | `500` | Минимальный размер отчёта в символах для проверки валидности |
| `TELEGRAM_BOT_TOKEN` | `...` | Токен бота Telegram |
| `TELEGRAM_ALLOWED_USER_IDS` | `212469653` | Белый список разрешённых пользователей Telegram (пусто = доступ закрыт для всех) |
| `NodePort` | `30880` | Внешний порт сервиса GPT-Researcher в Kubernetes |

---

## ⚠️ Известные ограничения (Known Limitations)

1. **Отмена фоновой генерации в Ollama (`/cancel`)**:
   При вызове команды `/cancel` бот завершает клиентскую сессию, освобождает очередь и устанавливает статус «🛑 Исследование остановлено». Однако апстрим-ядро GPT-Researcher может продолжать выполнение текущего LLM-запроса в Ollama до завершения текущего шага. Полное прерывание фоновых задач внутри ядра запланировано на этапе 5 (5.6).
2. **Политика доступа**:
   Если список `TELEGRAM_ALLOWED_USER_IDS` не задан, доступ закрыт для всех пользователей (fail-closed).

