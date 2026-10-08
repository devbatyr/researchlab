# 5. Схема развёртывания

Одна среда: кластер k3s на машине `voyager`. Других окружений нет.

```mermaid
flowchart TB
    internet(("Интернет<br/>Telegram API, Tavily,<br/>веб-источники"))

    subgraph LAN["Домашняя сеть 192.168.1.0/24"]
        subgraph GPU["GPU-сервер · 192.168.1.20"]
            ollama["Ollama :11434<br/>deepseek-r1:14b<br/>qwen3.5:9b<br/>nomic-embed-text"]
        end

        subgraph VOY["voyager · 192.168.1.21 · Ubuntu 26.04 · k3s v1.36 (одна нода)"]
            registry["Docker: registry:2<br/>localhost:5000"]

            subgraph K3S["k3s"]
                subgraph NS["namespace researchlab · Helm release researchlab (chart 0.3.0)"]
                    dbot["Deployment telegram-bot ×1<br/>strategy Recreate<br/>init: wait-for-postgres, migrate<br/>100m/256Mi → 1/1Gi"]
                    dgptr["Deployment gpt-researcher ×1<br/>strategy Recreate<br/>liveness tcp:8000, readiness /docs<br/>200m/512Mi → 2/4Gi"]
                    sspg["StatefulSet postgres ×1<br/>100m/256Mi → 1/512Mi"]
                    cj["CronJob postgres-backup<br/>0 4 * * *"]
                    svcg["Service gpt-researcher<br/>NodePort 8000 → 30880"]
                    svcp["Service postgres<br/>ClusterIP :5432"]
                    cm["ConfigMap researchlab-config"]
                    sec["Secret researchlab-secret<br/>TELEGRAM_BOT_TOKEN, TAVILY_API_KEY,<br/>OPENAI_API_KEY (заглушка)"]
                    secpg["Secret researchlab-postgres-secret<br/>POSTGRES_PASSWORD, DATABASE_URL<br/>resource-policy: keep"]
                    pvc[("PVC data-researchlab-postgres-0<br/>5Gi local-path")]
                end
                traefik["Traefik (kube-system)<br/>ingress выключен"]
            end

            hp1[("hostPath<br/>~/workspace/repos/researchlab/outputs")]
            hp2[("hostPath<br/>~/workspace/repos/researchlab/my-docs")]
        end
    end

    registry -. "образы" .-> dbot & dgptr & sspg
    dbot --> svcg --> dgptr
    dbot --> svcp --> sspg
    cj --> svcp
    sspg --- pvc
    dbot & dgptr & cj --- hp1
    dbot & dgptr --- hp2
    cm & sec -.-> dbot & dgptr
    secpg -.-> dbot & sspg & cj
    dgptr --> ollama
    dbot -- "/status" --> ollama
    dbot & dgptr --> internet
```

## Ключевые факты

| Что | Значение |
|---|---|
| Образы | Собираются на `voyager`, пушатся в `localhost:5000/researchlab/*`. `pullPolicy: Always`; версия — тегом (`telegram-bot:0.3.0`, `gpt-researcher:0.1.0`) |
| Хранилище отчётов | `hostPath` — папка `outputs/` прямо в этом репозитории на `voyager`. Отчёты видны в рабочей копии без копирования |
| База | PVC `local-path` 5 Gi (данные на диске `voyager`) |
| Бэкап | Каждый день в 04:00 → `outputs/backups/researchlab_YYYYMMDD_HHMMSS.dump`, хранится 7 штук |
| Доступ снаружи кластера | Только NodePort `30880` к ядру (веб-интерфейс GPT-Researcher и `/ws` для CLI). Бот входящих портов не имеет |
| Стратегия обновления | `Recreate` у бота (иначе два пода одновременно опрашивают Telegram → конфликт) и у ядра |
| Пароль БД | Генерируется при первой установке, при `helm upgrade` сохраняется через `lookup` |
| docker-compose | Альтернативный запуск без k3s (`docker-compose.yml`). Одновременно с кластером не запускать — два бота с одним токеном |

## Команды

```bash
# сборка и публикация
docker build -t localhost:5000/researchlab/telegram-bot:<версия> --target prod telegram_bot && docker push localhost:5000/researchlab/telegram-bot:<версия>
docker build -t localhost:5000/researchlab/gpt-researcher:<версия> . && docker push localhost:5000/researchlab/gpt-researcher:<версия>

# деплой (версию поднять в helm/researchlab/values.yaml)
helm upgrade --install researchlab ./helm/researchlab -n researchlab --create-namespace

# состояние и логи
kubectl -n researchlab get pods,svc,cronjob
kubectl -n researchlab logs deploy/researchlab-telegram-bot -f
kubectl -n researchlab logs deploy/researchlab-gpt-researcher -f

# база
kubectl -n researchlab exec -it researchlab-postgres-0 -- psql -U researchlab -d researchlab
```
