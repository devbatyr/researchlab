# Волна 2 — источники и контекст

Цель: писатель получает первоисточники нужной версии, в детерминированном порядке, без мусора и дублей, и видит
ярус доверия и версию каждого чанка. Состояние: **открыта 2026-10-16** (волна 1 закрыта, заголовки
чанков `[n] Source:` из MP-20 в кластере с ядром 0.3.14).

## 0. Рамки

**Можно менять:** патчи ядра для поиска, скрапинга, отбора и форматирования контекста (`retrievers/tavily`,
`scraper/`, `context/compression.py`, `skills/researcher.py`, патч 7a в части контекста); YAML профилей — новые поля
`primary_domains`, `secondary_domains`; общий `deny_domains` в `profiles/__init__.py` или отдельном YAML;
`models.py:to_gptr_payload` (pinned-подзапросы, аспекты); `values.yaml` (ручки ядра из MP-72); тесты.

**Нельзя менять:** тексты директив отчёта (кроме одной строки про версии в MP-11), валидатор, UI, модели.

## 0.1 Поправки после волны 1 и порядок фаз

**База волны 2** — конец волны 1 (ядро 0.3.14, бот 0.6.12): живые прогоны фазы 5 E1–E4, E6 × 2 и E5 из R-5.1 × 3
(`jlljm3qk`, `pkt5h43y`, `76liovmx`), пути — в `02-wave-1-prompts.md`. Время `research_report` там ≈ 62 с,
поэтому критерий 4 — ≤ 1,3× этой базы (≈ 80 с), detailed — ≤ 1,3× 529 с.

**Что волна 1 показала про источники** (вход для пунктов):
- ошибки, которые остались, модель честно берёт из источников: RFC `IORING_OP_SENDZC`/`IORING_REGISTER_TX_CTX`
  (LWN 2021) как текущий API, перепутанные Mode 2/3 из статьи о SPI, `sq_thread_idle=0` «никогда не спит»,
  `wal_compression = enable`, watermark и `CONFIG_RTE_LIBRTE_RING_DEBUG` из DPDK 16.04 → MP-11, MP-12;
- короткие общие подзапросы фазы 3 потеряли аспекты темы (`SEND_ZC`, `wal_sync_method`; `must_mention` E2 и E6
  ниже) → MP-13 (аспекты темы первыми);
- контекст подтем detailed без бюджета (backlog 2026-10-15) → MP-21 распространяется на подтемы.

**Как мерить.** Состав контекста офлайн-переиграть нельзя (поиск живой), поэтому метрики контекста считаются
скриптом по `trace.json` (`content.context`), а изменения поиска и отбора проверяются живыми прогонами. Каждая
фаза с изменением ядра заканчивается деплоем — только по разрешению владельца в промпте фазы.

| Фаза | Пункты | Деплой | Суть |
|---|---|---|---|
| 0 | PW-0.1–0.5 | нет | ярусы и deny в YAML, модуль метаданных источника, `context_metrics.py`, база волны 2 по метрикам, лист для MP-22 |
| 1 | MP-11, MP-21 | да | версия/тип/ярус в заголовке чанка, выбор новой версии, порядок, бюджет целыми чанками, дедуп, ≤ K на URL |
| 2 | MP-12, MP-13 | да | двухпроходный поиск по primary, deny, аспекты темы и pinned, `MAX_ITERATIONS` 6 |
| 3 | MP-22, MP-15 (гигиена) | да | порог сходства 0,70 (разметка ревьюера: порог мусор не отделяет); фильтр мусорных чанков (навигация, футеры, листинги с номерами строк, комментарии, списки литературы) и заголовки в bs-скрапере |
| 4 | MP-10, MP-15 (A/B) | да | A/B `advanced` и `tavily_extract` (кредиты Tavily — решение владельца) |
| 5 | приёмка | да | E1–E6 × 2, таблица «база → после», ручная сверка ревьюера |

**Фаза 0 (без деплоя, ядро не трогать):**
- **PW-0.1** `primary_domains` / `secondary_domains` в YAML профилей (по MP-12) и `profiles/deny_domains.yaml`;
  загрузка и тесты. В поиске пока не используются.
- **PW-0.2** Модуль метаданных источника (бот, чистые функции): ярус по домену и профилю, тип (`docs`, `source`,
  `mailing-list`, `forum`, `blog`, `other`), маркер версии из URL и `Title`, ключ документа без версии. Тесты на
  ≥ 20 реальных URL из трейсов (DPDK `api-1.7` / `latest`, LWN RFC, man7, lore, st.com, форумы). В фазе 1 ядро
  получит копию со сверочным тестом (как `degenerate_cut`).
- **PW-0.3** `scripts/context_metrics.py` по `trace.json`: разбор чанков (`[n] Source:` и старый `Source:`),
  по чанку — URL, домен, ярус, тип, версия, символы; по прогону — `primary_share`, доли по типам, чанков из deny,
  устаревших версий (есть новее того же документа или явный старый маркер), дублей абзацев, максимум чанков
  на URL, обрезан ли последний чанк бюджетом, число источников; по паре прогонов темы — совпадение первых 10
  источников.
- **PW-0.4** Таблица базы волны 2 по PW-0.3 (и для сравнения — база волны 0).
- **PW-0.5** Лист для MP-22: ~100 чанков из контекстов базы (поровну по темам), сходство `nomic-embed-text`
  с темой и максимум по подзапросам прогона, пустая колонка метки — размечает ревьюер.

## 1. Пункты

### MP-10 — Tavily `search_depth=advanced` (A/B)

- **Как.** Патч `tavily_search.py`: `search_depth` из env `TAVILY_SEARCH_DEPTH` (MP-72). A/B: E1–E6 по 2 прогона
  `basic` и `advanced`; сравнить долю первоисточников (по ярусам MP-12), число уникальных доменов, золотой счёт.
- **Цена.** `advanced` — вдвое больше кредитов Tavily на запрос.
- **Приёмка.** Таблица A/B в журнале; решение о значении по умолчанию — владелец, запись в `docs/DECISIONS.md`.

### MP-12 — доменные ярусы по профилю, стоп-лист, двухпроходный поиск

- **YAML профиля.**
  ```yaml
  primary_domains: [st.com, espressif.com, ti.com, nxp.com, infineon.com, microchip.com, nordicsemi.com]   # hardware
  secondary_domains: [github.com, readthedocs.io]
  ```
  Systems: `kernel.org`, `docs.kernel.org`, `man7.org`, `doc.dpdk.org`, `lwn.net`, `github.com`, `docs.rs`,
  `postgresql.org`, `raft.github.io`. Local AI: `arxiv.org`, `huggingface.co`, `github.com`. Due diligence —
  без primary (там первоисточник — разборы и сервис-мануалы), только deny. General — без ярусов.
  Общий `deny_domains`: магазины, агрегаторы, видео, соцсети (`otvertka.kz`, `chipdip.ru`, `youtube.com`,
  `pinterest.*`, `facebook.com`, …) — список ведётся в `profiles/deny_domains.yaml`.
- **Двухпроходный поиск.** В патче 5/ядре: pinned-подзапросы и запросы по аспектам (MP-13) сначала выполняются с
  `include_domains=primary` (ядро уже передаёт `query_domains` в Tavily), затем те же запросы без ограничения;
  URL из deny отбрасываются после поиска (ядро `exclude_domains` не передаёт). Число запросов к Tavily растёт
  ≤ 2×; время поиска — секунды.
- **Ярус в заголовке чанка.** `[n] Source: <url> | Tier: primary|secondary|community` по домену.
- **Метрика.** `quality.primary_share` — доля символов контекста из primary.
- **Приёмка.** На E4 среди источников есть `st.com`; магазинов/видео в контексте нет; `primary_share` в YAML и БД.

### MP-11 — версионная осведомлённость и тип источника

- **Извлечение.** Из URL и `Title`: маркеры версии (`api-1.7`, `/v2.4/`, `/latest/`, `/stable/`, `RM0090 Rev 19`,
  год в пути), тип (`docs` — официальная документация; `source` — код на GitHub/git.kernel.org; `mailing-list` /
  `RFC` — lore.kernel.org, lwn.net со словами «RFC», «patch», «proposal»; `forum` — stackoverflow, reddit, csdn;
  `blog`). Правила — регулярки в отдельном модуле ядра (патч), тесты на 20 реальных URL из трейсов.
- **Выбор версии.** Среди чанков одного документа разных версий (одинаковый путь после версии) оставлять самую
  новую; остальные — в `trace.json` как `dropped_old_versions`.
- **В заголовок чанка:** `| Version: 24.11 | Type: docs`.
- **В промпт отчёта одна строка:** «Prefer the newest version of a document; name the version when a fact depends
  on it. Mailing-list/RFC proposals are not merged APIs — say so if you cite them».
- **Приёмка.** На теме DPDK в контексте нет `api-1.7`, если есть более новая версия; LWN RFC по io_uring помечен
  `Type: mailing-list`; в отчёте упоминание такого источника сопровождается оговоркой.

### MP-21 — порядок, дедуп и бюджет контекста

- **Порядок.** Убрать влияние `random.shuffle`: чанки сортируются по (ярус, свежесть версии, сходство с
  подзапросом). Для режима `local`/`hybrid` документы владельца — всегда первыми.
- **Бюджет целыми чанками.** Вместо `context[:49152]` — набирать чанки по порядку, пока помещаются; ни один
  чанк не режется посередине.
- **Разнообразие.** Не более K чанков с одного URL (по умолчанию 4; env `MAX_CHUNKS_PER_SOURCE`).
- **Дедуп.** Чанки с одинаковым нормализованным текстом (нижний регистр, схлопнутые пробелы) или сходством ≥ 0.95 —
  один; зеркала (netlify-копия DPDK) исключаются.
- **Приёмка.** Два прогона одной темы дают один и тот же набор первых 10 источников; в контексте нет двух копий
  одного абзаца; `fyzch24f`-подобная обрезка ровно на границе бюджета невозможна (последний чанк целый).

### MP-22 — калибровка порога сходства

- **Как.** Офлайн на сохранённых контекстах `evals/contexts/`: для каждого чанка — сходство `nomic-embed-text`
  с подзапросом и ручная метка «по теме / мусор» (ревьюер, ~100 чанков). Построить распределение, выбрать порог и
  top-k, задать `SIMILARITY_THRESHOLD` явно (MP-72). При необходимости — порог по профилю.
- **Приёмка.** Таблица «порог → доля мусора / потеря нужного» в журнале; выбранное значение в `values.yaml`.

### MP-15 — гигиена скрапинга

- **Заголовки.** Патч bs-скрапера: `h1–h4` сохраняются как строки `#`-заголовков, чтобы чанки несли «крошки»
  раздела (тот же урок, что P32 для `.md`). Навигация, повторяющиеся строки меню и footer вырезаются.
- **A/B `tavily_extract`.** `SCRAPER=tavily_extract` против `bs` на E1–E6: символов полезного текста на страницу,
  доля «служебных» строк, золотой счёт. Решение — владелец (`tavily_extract` тратит кредиты).
- **Приёмка.** На странице doxygen чанк содержит заголовок функции/структуры; доля служебных строк ниже базы.

### MP-13 — подзапросы v2

- **Аспекты темы.** Бот (`to_gptr_payload`) разбирает тему детерминированно: `«<компонент>: a, b and c»` →
  запросы `<компонент> <a>`, `<компонент> <b>`, … (до 4). Они идут первыми, как pinned.
- **Pinned для Hardware** — только токены компонента (с цифрами/заглавными: `STM32 SPI`) + `reference manual`,
  а не вся тема; ≤ 6 слов.
- **Число запросов модели.** `MAX_ITERATIONS` 4 → 6 (явно в `values.yaml`); с двухпроходным поиском MP-12 общее
  число запросов к Tavily ≤ 2 × (6 + аспекты + pinned). Контекст ограничен бюджетом MP-21, не числом запросов.
- **Приёмка.** В `trace.json` по одному запросу на каждый аспект темы; pinned ≤ 6 слов; длительность поиска
  ≤ 60 с.

## 2. Приёмка волны

1. На E1–E6 (по 2 прогона): `primary_share` выше базы; устаревших версий в контексте нет при наличии новых;
   deny-доменов нет.
2. Состав контекста детерминирован (одинаковые первые 10 источников в двух прогонах).
3. Золотой счёт не ниже базы ни на одной теме; ложных пометок валидатора не больше.
4. Длительность прогона ≤ 1,3× базы.
5. Тесты на извлечение версии/типа, дедуп, бюджет целыми чанками, разбор аспектов.

## 3. Журнал

| Дата | Кто | Запись |
|---|---|---|
| 2026-10-15 | мозг проекта | Волна открыта. |
| 2026-10-16 | ревьюер | Волна 1 закрыта; добавлены поправки по её итогам, база (конец волны 1) и порядок фаз 0–5 (раздел 0.1). Старт — фаза 0 без деплоя. |
| 2026-10-16 | рабочий агент | **Фаза 0 (PW-0.1–0.5)** прямо в master, без деплоя и живых прогонов: ярусы и стоп-лист в YAML профилей, `source_meta.py`, `scripts/context_metrics.py`, база волны 2 и волны 0 по метрикам, лист для MP-22 (`evals/mp22_label_sheet.md`, 102 чанка). Тесты 774 passed / 4 skipped, ruff и mypy чистые. Подробности — «Фаза 0: результаты». |
| 2026-10-16 | ревьюер | PW-0.1–0.5 ✅ с замечаниями **R-0.1–R-0.3** (стоп-лист и старые версии PostgreSQL, см. «Ревью фазы 0»): diff `source_meta.py`, профилей, `context_metrics.py` и листа проверен; тесты — по отчёту агента (774 passed / 4 skipped). Лист MP-22 размечен (65 по теме / 37 мусор): порог сходства мусор не отделяет — MP-15 (гигиена) перенесён в фазу 3 к MP-22. Следующая — фаза 1 (MP-11, MP-21, R-0.1–0.3). |

## 4. Фаза 0: результаты

Ядро, `values.yaml`, `Chart.yaml` и тексты промптов не менялись; деплоя и живых прогонов нет. Сверка Ollama (`/api/embed`) шла при `running = 0` в `runs`.

### PW-0.1. Ярусы и стоп-лист

- **YAML профилей** (только новые поля): `hardware` — primary `st.com, espressif.com, ti.com, nxp.com, infineon.com, microchip.com, nordicsemi.com`, secondary `github.com, readthedocs.io, readthedocs.org`; `systems` — primary `kernel.org, man7.org, doc.dpdk.org, postgresql.org, raft.github.io, docs.rs`, secondary `lwn.net, github.com, readthedocs.io, readthedocs.org`; `local_ai` — primary `arxiv.org, huggingface.co`, secondary `github.com`; `due_diligence` и `general` — пустые списки. MP-12 не делит список `systems` на primary и secondary: `lwn.net` и `github.com` я отнёс к secondary (как `github.com` в hardware), остальное — к primary; `docs.kernel.org` отдельно не вписан, он матчится как поддомен `kernel.org`. `readthedocs.org` добавлен рядом с `readthedocs.io` (старый домен того же сервиса; в трейсах `dpdk.readthedocs.org`).
- **`profiles/deny_domains.yaml`** (в каталоге `telegram_bot/app/domain/profiles/`; загрузчик профилей его пропускает): магазины и каталоги приложений (`otvertka.kz, chipdip.ru, aliexpress.*, amazon.*, ebay.*, ozon.ru, wildberries.ru, alibaba.com, apps.apple.com, play.google.com`), агрегаторы и авто-пересказы (`emergentmind.com, getmulti.ai, slideshare.net, scribd.com, lobste.rs, news.ycombinator.com`), зеркало (`netlify.app`), видео (`youtube.com, youtu.be, vimeo.com, rutube.ru, tiktok.com`), соцсети (`x.com, twitter.com, facebook.com, instagram.com, linkedin.com, pinterest.*, vk.com, t.me, threads.net`).
- **Что нашёл в трейсах** (в `outputs/` лежат 32 трейса, 176 доменов; записей про `otvertka.kz` и `chipdip.ru` там нет — они из прежних прогонов, взяты из ТЗ): `youtube.com` (9 прогонов), `x.com` (6), `emergentmind.com` (12), `getmulti.ai` (2), `slideshare.net`, `linkedin.com`, `apps.apple.com`, `dreamy-noether-22777e.netlify.app` (зеркало DPDK). Из них сам выбор «агрегатор / авто-пересказ» для `emergentmind.com`, `getmulti.ai`, `lobste.rs`, `news.ycombinator.com` и «зеркало» для `netlify.app` — моё решение, ревьюер подтверждает или убирает. Не внёс, но встречается часто: `codemia.io`, `dev.to`, `unixism.net`, `kernel-internals.org`, `manpages.debian.org`, `man.archlinux.org` — это ярус `community`/блоги, не мусор по домену.
- **Загрузка.** `get_profile()` теперь отдаёт `primary_domains`, `secondary_domains`, `deny_domains`; `load_deny_domains()`. Поддомены матчатся (`docs.kernel.org` → `kernel.org`, `foo.readthedocs.io`), `name.*` — любой публичный суффикс (`pinterest.com`, `pinterest.co.uk`). В поиске не используются.

### PW-0.2. Метаданные источника (`telegram_bot/app/domain/source_meta.py`)

Функции: `tier(url, profile)`, `source_type(url, title, text="")`, `version(url, title)`, `doc_key(url)`, а также `version_key`, `is_old_marker`, `host_matches`. Без зависимостей от бота. Порядок `tier`: deny → форум (даже на домене вендора: `community.st.com` = `community`) → primary → secondary → community. Порядок типа: mailing-list → forum → source → docs → blog → other.

- **Версия.** Из URL: `api-1.7`, `guides-21.02`, `/en/v16.04/`, `/doc/html/v5.6/`, `/docs/8.1/`, `/v2.4/`, `/2.4/` (но не `0902.0` — папка hypermail), `/latest|stable|current|devel/`; из Title: `RM0090 … Rev 19` → `Rev 19`, `… 21.02.0 documentation`, `Documentation: 18:`, `v2.4`; год в пути `/2020/08/24/`, `/2014-March/`. `doc_key`: хост и путь без сегментов версии (`api-1.7/x.html` = `api/x.html`; `readthedocs.org` = `readthedocs.io`; `www.kernel.org/doc/html/v5.6/` = `docs.kernel.org/`). Явный старый маркер (`OLD_BEFORE`): только DPDK ниже 17 (watermark удалён в 17.05, ревью G7).
- **Тесты.** `tests/test_source_meta.py` — 40 реальных URL (из трейсов волн 0–1: DPDK `api-1.7`/`api-1.8`/`api`/`guides-21.02`/`guides`/readthedocs `v16.04`, `mails.dpdk.org`, narkive, lkml, lore, LWN, man7, docs.kernel.org, kernel.org `v5.6`, postgresql 8.1/current, interdb, github blob, docs.rs, st.com RM0090, community.st.com, signalintegrityjournal, ti.com video, chelseatroy, dev.to, arxiv, стоп-лист) и правила версии, порядка, `doc_key`; `tests/test_profiles.py` — поля профилей, стоп-лист, матчинг хостов.

Таблица (ярус по профилю темы; `—` = нет):

| URL | профиль | ярус | тип | версия |
|---|---|---|---|---|
| doc.dpdk.org/api-1.7/rte__ring_8h.html | systems | primary | docs | 1.7 (старый маркер) |
| doc.dpdk.org/api/rte__ring_8h.html | systems | primary | docs | — |
| doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html | systems | primary | docs | 21.02 |
| doc.dpdk.org/guides/prog_guide/ring_lib.html | systems | primary | docs | 26.07.0 (из Title) |
| dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html | systems | secondary | docs | 16.04 (старый маркер) |
| mails.dpdk.org/archives/dev/2014-March/001741.html | systems | community | mailing-list | 2014 |
| dev.dpdk.narkive.com/…/dpdk-patch-ring-fix-c11-memory-ordering-issue | systems | community | mailing-list | — |
| lkml.indiana.edu/hypermail/linux/kernel/0902.0/01759.html | systems | community | mailing-list | — |
| lore.kernel.org/io-uring/…/T/ (Title «[RFC 0/3] …») | systems | primary | mailing-list | — |
| lwn.net/Articles/879724 («Zero-copy network transmission with io_uring») | systems | secondary | other; **mailing-list** при `RFC`/`patch set`/`proposal` в тексте | — |
| lwn.net/Articles/810414 | systems | secondary | other | — |
| man7.org/linux/man-pages/man2/io_uring_setup.2.html | systems | primary | docs | — |
| docs.kernel.org/networking/msg_zerocopy.html | systems | primary | docs | — |
| kernel.org/doc/html/v5.6/core-api/pin_user_pages.html | systems | primary | docs | 5.6 |
| postgresql.org/docs/8.1/runtime-config-wal.html | systems | primary | docs | 8.1 |
| postgresql.org/docs/current/wal-internals.html | systems | primary | docs | current |
| wiki.postgresql.org/wiki/Full_page_writes | systems | primary | other | — |
| interdb.jp/pg/pgsql09/04.html | systems | community | other | — |
| github.com/torvalds/linux/blob/master/fs/eventfd.c | systems | secondary | source | — |
| docs.rs/io-uring/latest/io_uring/struct.Submitter.html | systems | primary | docs | latest |
| st.com/resource/en/reference_manual/rm0090-….pdf («RM0090 … Rev 19») | hardware | primary | docs | Rev 19 |
| community.st.com/stm32-mcus-products-25/spi-timing-117617 | hardware | **community** | forum | — |
| signalintegrityjournal.com/articles/967-introduction-to-spi-interface | hardware | community | blog | — |
| ti.com/video/6246789954001 | hardware | primary | other | — |
| github.com/Traumflug/Teacup_Firmware/blob/master/spi-stm32.c | hardware | secondary | source | — |
| chelseatroy.com/2020/08/24/raft-8-log-replication-part-3 | systems | community | other | 2020 |
| dev.to/dhanani_ansh/… | systems | community | blog | — |
| arxiv.org/html/2004.05074v2 | local_ai | primary | other | — |
| youtube.com/watch…, x.com/…, pinterest.co.uk/…, chipdip.ru/…, otvertka.kz/…, emergentmind.com/… | любой | deny | other | — |
| dreamy-noether-22777e.netlify.app/guides/… | systems | deny | docs | — |
| stackoverflow.com/…, reddit.com/…, blog.csdn.net/… | hardware | community | forum | — |

**Спорные случаи** (ревьюеру решить):
1. **LWN RFC.** По Title статья 879724 «Zero-copy network transmission with io_uring» не содержит RFC/patch/proposal; признак есть только в тексте (в части чанков). Поэтому `source_type(url, title, text)` принимает текст страницы и для lwn.net ищет `RFC`, `patch set`, `[PATCH`, `proposal`; «просто patch» в тексте не считается (слишком много ложных). Следствие для фазы 1: тип нужно решать **по URL**, объединив чанки страницы, а не по одному чанку. Так же помечается LWN 776703 («Ringing in a new asynchronous I/O API», слово «proposal» в тексте) и 726917, 1095713.
2. **`blog` и `other`.** `blog` — широкое правило: `github.io`, `dev.to`, `medium`, `substack`, `blog.*`, пути `/blog/`, `/posts/`, `/articles/`. Поэтому `signalintegrityjournal.com/articles/…` — `blog`, хотя это журнал; `interdb.jp` (онлайн-книга о внутренностях PostgreSQL), `chelseatroy.com`, `arxiv.org` — `other`.
3. **Видео на домене вендора.** `ti.com/video/…` — primary по домену, тип `other`.
4. **`raft.github.io`** — primary/docs, хотя домен `github.io` в типах остальных — блог.
5. **Старый маркер** только для DPDK (<17); для PostgreSQL 8.1 устаревание считается лишь относительно более новой копии того же документа в том же контексте.
6. **`github.com/…/discussions/…`** — форум по пути `/discussions/`; **`github.com/…` без `blob/tree/raw`** — `other`.

### PW-0.3. `scripts/context_metrics.py`

Запуск: `scripts/context_metrics.py RUN…` (JSON), `--table [--by-topic]`, `--lists`, `--pair A B`; профиль берётся из `report.md` прогона (или JSON волны 0), `--profile` переопределяет. Разбор чанков — оба формата заголовка (`Source:` и `[n] Source:`; заголовок = строка `Source: …` и сразу за ней `Title:`, поэтому слово «Source:» внутри текста не режет чанк). n — из заголовка, иначе из `content.source_map`, иначе по порядку первого появления URL в прогоне. По чанку: n, URL, домен, ярус, тип, версия, `doc_key`, символы. По контексту и по прогону: `primary_share` и доли по ярусам и типам (по символам), чанки и символы из deny, устаревшие чанки (есть более новая версия того же `doc_key` в том же контексте — «без версии» и `latest` считаются новейшими — или явный старый маркер), дубли абзацев (строка ≥ 40 симв., нормализованный текст — нижний регистр, схлопнутые пробелы — уже встречался в том же контексте), максимум чанков на URL, «контекст на границе бюджета» (длина ≥ 49 152: срез по символам, поэтому последний чанк не целый), число источников, первые 10 источников и их сравнение для пары.

**Detailed.** `content.context` — список: первый элемент основной контекст, остальные — по одному на подтему, в порядке трейса; имён подтем в трейсе нет, поэтому контексты подтем помечены только порядком. Метрики считаются по каждому контексту отдельно (`contexts[i]`) и сводятся в `summary` (счётчики — суммы по контекстам, доли — с весом в символах; «у бюджета» — `k/n` контекстов). Контексты подтем в базе волны 1 заканчиваются на 33–42 тыс. символов (бюджет к ним не применялся), у основного — ровно 49 152.

Тесты: `tests/test_context_metrics.py` (14): оба формата, слово `Source:` в тексте, источники номера, доли по символам, устаревшие (DPDK `api-1.7`, PostgreSQL 8.1 против `current`, одиночный DPDK 16.04), дубли, максимум на URL, бюджет, пустой контекст, профиль из метаданных, detailed, файл волны 0, пара, таблица, списки проблемных URL.

### PW-0.4. База волны 2 по метрикам

Таблица `scripts/context_metrics.py --table --by-topic` по 13 прогонам (фаза 5 волны 1: E1–E4, E6 × 2; E5 из R-5.1 × 3). Доли — по символам чанков, %; `at budget` — контекстов у бюджета; E5 — сумма по шести контекстам (основной + 5 подтем).

| run | topic | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| h7az3u6r | E1 | 11 | 44 | 49066 | 52.9 | 11.1 | 26.9 | 5 | 63.9 | 0.0 | 0.0 | 0.0 | 0.0 | 12 | 53 | 9 | 1/1 |
| zxnso2zv | E1 | 12 | 42 | 49069 | 33.7 | 6.2 | 50.9 | 5 | 60.8 | 1.8 | 20.2 | 0.0 | 0.0 | 10 | 76 | 8 | 1/1 |
| 2shfts2m | E2 | 15 | 43 | 49068 | 32.1 | 13.7 | 52.0 | 1 | 50.9 | 0.0 | 6.6 | 0.0 | 15.9 | 0 | 13 | 6 | 1/1 |
| erinejiw | E2 | 15 | 43 | 49068 | 15.1 | 20.2 | 62.5 | 1 | 52.4 | 0.0 | 8.5 | 0.0 | 7.6 | 0 | 12 | 6 | 1/1 |
| 2k6s344w | E3 | 17 | 43 | 49068 | 0.0 | 0.0 | 100.0 | 0 | 0.0 | 0.0 | 0.0 | 8.4 | 60.3 | 0 | 22 | 5 | 1/1 |
| gvnmiz4a | E3 | 16 | 44 | 49065 | 0.0 | 12.3 | 87.6 | 0 | 0.0 | 12.3 | 0.0 | 8.8 | 37.4 | 0 | 12 | 9 | 1/1 |
| ezvqh5zl | E4 | 8 | 43 | 49068 | 0.0 | 4.6 | 94.5 | 1 | 0.0 | 31.2 | 0.0 | 0.0 | 45.1 | 0 | 12 | 10 | 1/1 |
| kalaf62y | E4 | 13 | 42 | 49070 | 0.0 | 9.9 | 90.1 | 0 | 0.0 | 30.3 | 0.0 | 2.7 | 28.6 | 0 | 15 | 9 | 1/1 |
| qmo4m4u7 | E6 | 15 | 42 | 49070 | 10.5 | 20.2 | 69.4 | 0 | 12.7 | 20.2 | 0.0 | 0.0 | 53.2 | 0 | 18 | 8 | 1/1 |
| oggkskwq | E6 | 14 | 40 | 49074 | 6.2 | 4.5 | 75.5 | 5 | 6.2 | 4.5 | 0.0 | 0.0 | 54.1 | 0 | 17 | 8 | 1/1 |
| jlljm3qk | E5 | 41 | 222 | 247448 | 13.7 | 15.4 | 70.5 | 3 | 50.1 | 5.6 | 1.5 | 0.0 | 21.9 | 0 | 86 | 8 | 1/6 |
| pkt5h43y | E5 | 40 | 230 | 254596 | 15.2 | 24.3 | 57.9 | 8 | 43.8 | 4.9 | 5.3 | 2.2 | 18.4 | 0 | 83 | 10 | 1/6 |
| 76liovmx | E5 | 33 | 228 | 254581 | 14.5 | 41.4 | 39.7 | 10 | 30.1 | 10.5 | 10.6 | 0.0 | 10.9 | 0 | 74 | 10 | 1/6 |
| **mean** (2) | E1 | **11.5** | **43.0** | **49067.5** | **43.3** | **8.7** | **38.9** | **5.0** | **62.3** | **0.9** | **10.1** | **0.0** | **0.0** | **11.0** | **64.5** | **8.5** | **2/2** |
| **mean** (2) | E2 | **15.0** | **43.0** | **49068.0** | **23.6** | **16.9** | **57.2** | **1.0** | **51.6** | **0.0** | **7.5** | **0.0** | **11.8** | **0.0** | **12.5** | **6.0** | **2/2** |
| **mean** (2) | E3 | **16.5** | **43.5** | **49066.5** | **0.0** | **6.2** | **93.8** | **0.0** | **0.0** | **6.2** | **0.0** | **8.6** | **48.8** | **0.0** | **17.0** | **7.0** | **2/2** |
| **mean** (2) | E4 | **10.5** | **42.5** | **49069.0** | **0.0** | **7.2** | **92.3** | **0.5** | **0.0** | **30.8** | **0.0** | **1.4** | **36.9** | **0.0** | **13.5** | **9.5** | **2/2** |
| **mean** (3) | E5 | **38.0** | **226.7** | **252208.3** | **14.5** | **27.0** | **56.0** | **7.0** | **41.3** | **7.0** | **5.8** | **0.7** | **17.1** | **0.0** | **81.0** | **9.3** | **3/18** |
| **mean** (2) | E6 | **14.5** | **41.0** | **49072.0** | **8.3** | **12.3** | **72.5** | **2.5** | **9.4** | **12.3** | **0.0** | **0.0** | **53.7** | **0.0** | **17.5** | **8.0** | **2/2** |

Для сравнения — **база волны 0** (`evals/contexts/*.json`, 12 прогонов; ярусы по профилям с PW-0.1, пометка `deny` по новому стоп-листу — в волне 0 стоп-листа не было):

| run | topic | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 22zskrif | E3 | 16 | 43 | 49067 | 0.0 | 0.0 | 96.2 | 2 | 0.0 | 0.0 | 0.0 | 0.0 | 65.0 | 0 | 8 | 7 | 1/1 |
| bnqvuoh4 | E6 | 16 | 42 | 49070 | 0.0 | 0.0 | 86.5 | 6 | 2.3 | 0.0 | 0.0 | 0.0 | 46.8 | 0 | 8 | 8 | 1/1 |
| fgfloe6b | E1 | 12 | 43 | 49068 | 30.2 | 13.6 | 50.7 | 2 | 36.9 | 7.0 | 0.0 | 0.0 | 44.1 | 7 | 69 | 6 | 1/1 |
| kgftsm7s | E4 | 12 | 41 | 49072 | 0.0 | 2.3 | 88.4 | 4 | 9.2 | 20.4 | 0.0 | 6.6 | 39.3 | 0 | 14 | 8 | 1/1 |
| kjfcm2cq | E4 | 15 | 43 | 49068 | 2.2 | 7.0 | 89.8 | 1 | 0.0 | 27.9 | 0.0 | 12.2 | 45.6 | 0 | 9 | 8 | 1/1 |
| kqyea2v4 | E3 | 11 | 33 | 38791 | 0.0 | 0.0 | 92.5 | 3 | 10.3 | 0.0 | 0.0 | 0.0 | 47.4 | 0 | 8 | 8 | 0/1 |
| okiaxwca | E1 | 14 | 42 | 49070 | 44.6 | 30.3 | 19.7 | 2 | 65.0 | 9.9 | 5.3 | 0.0 | 7.7 | 9 | 83 | 6 | 1/1 |
| p7urhfrj | E5 | 43 | 228 | 251444 | 25.9 | 9.0 | 57.6 | 16 | 51.5 | 0.1 | 6.2 | 2.4 | 14.3 | 0 | 95 | 10 | 1/6 |
| r6cxz6oc | E6 | 16 | 44 | 49066 | 10.0 | 0.0 | 90.0 | 0 | 11.3 | 0.0 | 0.0 | 0.0 | 64.8 | 0 | 9 | 6 | 1/1 |
| rjedodvf | E2 | 12 | 38 | 41103 | 16.2 | 2.6 | 73.2 | 3 | 44.7 | 0.0 | 2.6 | 0.0 | 20.4 | 0 | 5 | 7 | 0/1 |
| wdilibov | E3 | 15 | 44 | 49065 | 0.0 | 0.0 | 94.3 | 3 | 8.9 | 0.0 | 0.0 | 0.0 | 63.4 | 0 | 8 | 9 | 1/1 |
| xyjv5v55 | E2 | 13 | 44 | 49066 | 27.5 | 2.2 | 62.4 | 3 | 53.0 | 0.0 | 2.2 | 0.0 | 9.1 | 0 | 9 | 7 | 1/1 |
| **mean** (2) | E1 | **13.0** | **42.5** | **49069.0** | **37.4** | **21.9** | **35.2** | **2.0** | **51.0** | **8.4** | **2.6** | **0.0** | **25.9** | **8.0** | **76.0** | **6.0** | **2/2** |
| **mean** (2) | E2 | **12.5** | **41.0** | **45084.5** | **21.9** | **2.4** | **67.8** | **3.0** | **48.9** | **0.0** | **2.4** | **0.0** | **14.8** | **0.0** | **7.0** | **7.0** | **1/2** |
| **mean** (3) | E3 | **14.0** | **40.0** | **45641.0** | **0.0** | **0.0** | **94.3** | **2.7** | **6.4** | **0.0** | **0.0** | **0.0** | **58.6** | **0.0** | **8.0** | **8.0** | **2/3** |
| **mean** (2) | E4 | **13.5** | **42.0** | **49070.0** | **1.1** | **4.7** | **89.1** | **2.5** | **4.6** | **24.1** | **0.0** | **9.4** | **42.5** | **0.0** | **11.5** | **8.0** | **2/2** |
| **mean** (1) | E5 | **43.0** | **228.0** | **251444.0** | **25.9** | **9.0** | **57.6** | **16.0** | **51.5** | **0.1** | **6.2** | **2.4** | **14.3** | **0.0** | **95.0** | **10.0** | **1/6** |
| **mean** (2) | E6 | **16.0** | **43.0** | **49068.0** | **5.0** | **0.0** | **88.2** | **3.0** | **6.8** | **0.0** | **0.0** | **0.0** | **55.8** | **0.0** | **8.5** | **7.0** | **2/2** |

Первые 10 источников в паре прогонов одной темы (множество / совпадение с начала): E1 6/0, E2 6/0, E3 1/0, E4 5/1, E6 8/4; E5 (три прогона) 3/0, 1/0, 3/0. Из стоп-листа в контекстах базы волны 2: `emergentmind.com` 16 чанков, `youtube.com` 9, `getmulti.ai` 8, `x.com` 5, `apps.apple.com` 1; в базе волны 0: `emergentmind.com` 24, `x.com` 11, `linkedin.com` 4, `slideshare.net` 4, `youtube.com` 2.

**mailing-list / RFC, forum и устаревшие версии по темам** (база волны 2, `--lists`; чанков = символы чанков URL во всех прогонах темы):

#### E1
- **mailing-list** (1 URL): 
  - https://dev.dpdk.narkive.com/iPnSGo2f/dpdk-patch-ring-fix-c11-memory-ordering-issue — community, version None, в 1 прогонах, 9893 симв.
- **forum** (0 URL): нет
- **stale** (3 URL): 
  - https://doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html — primary, version 21.02, в 1 прогонах, 10574 симв.
  - https://doc.dpdk.org/guides-25.11/prog_guide/ring_lib.html — primary, version 25.11, в 1 прогонах, 10019 симв.
  - http://dpdk.readthedocs.org/en/v16.04/prog_guide/ring_lib.html — secondary, version 16.04, в 2 прогонах, 5505 симв.
#### E2
- **mailing-list** (1 URL): 
  - https://lwn.net/Articles/879724 — secondary, version None, в 2 прогонах, 7435 симв.
- **forum** (0 URL): нет
- **stale** (0 URL): нет
#### E3
- **mailing-list** (0 URL): нет
- **forum** (1 URL): 
  - https://github.com/etcd-io/etcd/discussions/19559 — community, version None, в 2 прогонах, 8427 симв.
- **stale** (0 URL): нет
#### E4
- **mailing-list** (0 URL): нет
- **forum** (1 URL): 
  - https://community.st.com/stm32-mcus-60/how-is-my-spi-s-baudrate-calculated-using-stm32cubemx-120743 — community, version None, в 1 прогонах, 1328 симв.
- **stale** (0 URL): нет
#### E5
- **mailing-list** (4 URL): 
  - https://lwn.net/Articles/879724 — secondary, version None, в 3 прогонах, 32081 симв.
  - https://lwn.net/Articles/1095713 — secondary, version None, в 1 прогонах, 4902 симв.
  - https://lwn.net/Articles/726917 — secondary, version None, в 1 прогонах, 4045 симв.
  - https://lwn.net/Articles/776703 — secondary, version None, в 1 прогонах, 3072 симв.
- **forum** (1 URL): 
  - https://github.com/axboe/liburing/discussions/1149 — community, version None, в 1 прогонах, 5715 симв.
- **stale** (0 URL): нет

Отдельно по заданным пунктам:
- **LWN RFC по io_uring** (`lwn.net/Articles/879724`, «Zero-copy network transmission with io_uring», 2021): E2 — в обоих прогонах (3 чанка, 3255 и 4180 симв.); E5 — во всех трёх (7 чанков 7778 симв.; 14 чанков 16 219 симв.; 25 чанков 28 580 симв.); в базе волны 0 — в `p7urhfrj` (10 чанков), `rjedodvf`, `xyjv5v55`. Тип `mailing-list` ставится по тексту (см. спорный случай 1).
- **doc.dpdk.org / DPDK старых версий** (E1): в `h7az3u6r` — `guides-21.02` (9 чанков, 10 574 симв.) и `dpdk.readthedocs.org/en/v16.04` (3 чанка, 3323 симв.); в `zxnso2zv` — `v16.04` (2 чанка, 2182 симв.); `guides-25.11` (старше `guides/` 26.07.0) — в одном прогоне. В базе волны 0: `doc.dpdk.org/api-1.7/rte__ring_8h.html` (4 чанка, 4389 симв.) и `v16.04` (5 чанков) в `okiaxwca`; `guides-21.02` (6 чанков) в `fgfloe6b`. `api-1.7` в базе волны 2 нет.
- **Статьи SPI с режимами** (E4): `signalintegrityjournal.com/articles/967-introduction-to-spi-interface` — статья с перепутанными Mode 2/3 — в `ezvqh5zl` (8 чанков, 8401 симв.); `controllerstech.com/how-to-use-spi-with-stm32` в том же прогоне; в `kalaf62y` — `totalphase.com/blog/2024/07/understanding-spi-clock-signals-…` (1 чанк); в базе волны 0 — `blog.embeddedexpert.io?p=2207` (`kgftsm7s`). Форум: `community.st.com/…baudrate-calculated…` (1328 симв., 1 прогон).

### PW-0.5. Лист для MP-22

`evals/mp22_label_sheet.md`, генератор — `scripts/mp22_label_sheet.py` (Ollama `192.168.1.20:11434`, `nomic-embed-text`, без префиксов, как в ядре; проверка `running = 0` — перед обращением). 102 чанка из 1106 чанков контекстов базы волны 2, по 17 на тему (E1–E6), дубли текста исключены, не более 3 чанков на URL, выбор равномерный по сходству с темой от самых близких до самых далёких. Колонки: id, тема, run_id, n, URL, ярус, сходство с темой, максимум по подзапросам прогона, первые ~400 символов, пустая «метка». В заголовке листа — темы и подзапросы каждого прогона. Сходство с темой: минимум 0,524, квартили 0,707 / 0,750 / 0,800, максимум 0,896; максимум по подзапросам: 0,534 / 0,731 / 0,764 / 0,807 / 0,896. Ярусы выбранных: community 75, primary 13, secondary 9, deny 5. Примечание: в каждом прогоне полная тема входит в подзапросы (pinned), поэтому у части чанков «максимум по подзапросам» равен сходству с темой.

## 5. Ревью фазы 0 (ревьюер)

**Спорные случаи агента — решения:** 1 — принято: тип LWN по тексту, в фазе 1 тип решается по URL (объединение текста
всех чанков страницы). 2, 3, 4, 6 — принято как есть. 5 — см. R-0.3. `lwn.net` в secondary у systems — принято (LWN
пишет и про RFC). Стоп-лист: `emergentmind.com`, `getmulti.ai` (авто-пересказы), `lobste.rs`,
`news.ycombinator.com` (доски ссылок) — подтверждаю; `netlify.app` — см. R-0.2.

- **R-0.1** `amazon.*` по правилу «хост или поддомен» запрещает `docs.aws.amazon.com` и `aws.amazon.com` (проверено на
  регулярке `host_matches`). Шаблон `name.*` должен матчить только сам `name.<суффикс>` (и `www.`), без поддоменов;
  тест: `docs.aws.amazon.com` — не deny, `amazon.de` — deny.
- **R-0.2** `netlify.app` целиком — слишком широко (на нём блоги и документация проектов). Вписать только зеркало
  `dreamy-noether-22777e.netlify.app`.
- **R-0.3** Явный старый маркер для PostgreSQL: документация ниже 14 (поддерживаемые на 2026-10 — 14–18) —
  `is_old_marker` = true. В волне 1 ошибки E6 шли из старых значений (`checkpoint_completion_target` 0.5).
  Отсечку держать в `OLD_BEFORE` рядом с DPDK.

**Что показала база (вход для фаз 1–3):** дублей абзацев в E1 53–76 на контекст (одна страница DPDK в 2–3 версиях),
в E5 ≈ 80; до 8–10 чанков с одного URL; `primary_share` 0 на E3 и E4 (`raft.github.io`, `st.com` в контекст не
попали) — это MP-12; совпадение первых 10 источников в паре — от 1 до 8, критерий 2 волны жёсткий и проверяется
после MP-13; LWN RFC 879724 — во всех прогонах io_uring.

**Разметка MP-22** (`evals/mp22_label_sheet.md`, 102 чанка; размечено субагентом ревьюера вслепую к сходству,
проверено мной выборочно): по теме 65, мусор 37, пограничных 28. Порог по «максимуму по подзапросам»:

| порог | мусор остаётся (из 37) | по теме теряется (из 65) |
|---|---|---|
| 0,60 | 33 | 0 |
| 0,65 | 32 | 0 |
| 0,70 | 29 | 3 |
| 0,72 | 24 | 6 |
| 0,75 | 15 | 18 |
| 0,78 | 9 | 33 |
| 0,80 | 6 | 44 |

Вывод: порог сходства мусор не отделяет; разумный диапазон 0,70 (почти без потерь). Мусор с высоким сходством —
структурный: шапки и навигация (заголовок страницы поднимает сходство), футер YouTube, листинги кода с номерами
строк, файлы doxygen-справочника, комментарии LWN, списки литературы, соседние темы. Это работа MP-15 (гигиена)
и фильтра чанков, поэтому MP-15 (без A/B) перенесён в фазу 3 к MP-22.
| 2026-10-16 | рабочий агент | **Фаза 1 (R-0.1–0.3, MP-11, MP-21)** прямо в master: стоп-лист и старые версии PostgreSQL (R-0.1–0.3); заголовок чанка `[n] Source: <url> \| Tier \| Type [\| Version [(old)]]`, выбор новейшей версии, фиксированный порядок, не более 4 чанков на URL, дедуп, бюджет целыми чанками, `content.context_stats` / `dropped_old_versions` (ядро `0.3.15`); `quality.context` (бот `0.6.13`); helm revision 37; смоук и 12 живых прогонов — «Фаза 1: результаты». |
| 2026-10-16 | ревьюер | Владелец поручил ревьюеру и рабочему агенту довести волну 2 без него, деплои волны 2 разрешены. Фаза 1 (R-0.1–0.3, MP-11, MP-21) ✅ с замечаниями **R-1.1–R-1.3** (см. «Ревью фазы 1»): заголовки, `dropped_old_versions`, `context_stats` и находки агента проверены по `trace.json` (`f5psrnvy`, `y5ki2x73`); тесты — по отчёту агента (810 passed / 4 skipped); revision 37, ядро 0.3.15, бот 0.6.13. Дубли абзацев 65 → 3 (E1), 82 → 12 (E5), у бюджета 0, ≤ 4 чанков на URL, время 0,65–0,98× базы. Находка агента — ошибка нумерации 15a волны 1 (чанк после пробела шёл под чужим номером) — исправлена. |

## 6. Фаза 1: результаты

### Где ядро собирало контекст (MP-21) и что изменено

- `gpt_researcher/skills/researcher.py`, `_search_relevant_source_urls`: `random.shuffle(new_search_urls)` — порядок скрапинга новых URL. Оставлен: на состав контекста не влияет, т.к. порядок задаёт сборщик (ниже).
- `skills/researcher.py`, `_get_context_by_web_search`: контексты подзапросов (`asyncio.gather` — порядок подзапросов сохраняется) склеиваются `" ".join(context)`; `context/compression.py`, `ContextCompressor.__pretty_print_docs`: блок `Source: <url>\nTitle: …\nContent: …` на чанк, до 10 чанков (по ~1000 симв.) на подзапрос. **Первый чанк каждого подзапроса после первого начинается с пробела** (`" Source:"`).
- `actions/report_generation.py`: `generate_report` (патч 7a) и `write_report_introduction` (патч 7b) резали контекст `context[:_max_ctx_chars]` (49 152 = `OLLAMA_NUM_CTX` 32 768 × `PROMPT_CONTEXT_SHARE` 0,5 × `CHARS_PER_TOKEN` 3). `write_conclusion` (7c) получает текст отчёта, не источники — не менялся. Подотчёты detailed идут через тот же `generate_report`, введение — через `write_report_introduction` (теперь получает `headers`: патч 17g правит `skills/writer.py`).
- Теперь: патчи 17a–17h. Модули `researchlab_source_meta.py` (дословная копия `source_meta.py` бота, тест сверяет тексты) и `researchlab_context.py` ставятся в `gpt_researcher/` (исходники — `scripts/core_ext/`, копируются `Dockerfile`). `build_context`: (1) метаданные URL один раз по title и объединённому тексту всех его чанков; (2) из версий одного `doc_key` остаётся новейшая (без версии и `latest` — новейшие), остальные — в `content.dropped_old_versions` (`url`, `version`, `kept_url`, `context`); (3) порядок: ярус primary→secondary→community→deny, новая версия раньше, затем URL и позиция на странице (сходства с подзапросом чанки не несут — не используется); (4) идентичные чанки — один; (5) не более `MAX_CHUNKS_PER_SOURCE` (4, ConfigMap/values `config.maxChunksPerSource`) чанков на URL; (6) повторные абзацы (≥ 40 симв., нормализованный текст; строки `Title:` не считаются) со второй копии вырезаются, пустой чанк уходит; (7) бюджет — целыми чанками по порядку (заголовок оплачивается один раз на URL; первый чанк берётся всегда); (8) нумерация реестром прогона и группировка чанков URL под одним заголовком. Контекст без заголовков `Source:` (локальные документы без URL — первыми, без метаданных) идёт старым путём со срезом. `content.context` теперь — ровно тот текст, что видит модель (с `[n]` и метаданными); `content.context_stats` — запись на каждый контекст (`label` — запрос или название подтемы, `kind`, `before`/`after`: чанки, URL, символы, максимум чанков на URL, дубли; `dropped`: старые версии, дубли чанков, лимит на URL, дубли абзацев, пустые, бюджет).
- Правило 7 в `build_universal_rules` (дословно из MP-11; `report_instructions` max 2243 ≤ 2500, универсальные правила ≤ 1200 симв., тесты). Бот: `source_tiers` (primary/secondary/deny профиля) в `headers` payload; `quality.context` в YAML отчёта и `runs.quality` (общий код — `app/domain/context_analysis.py`, `scripts/context_metrics.py` его импортирует).
- **Найдено по ходу (ошибка волны 1):** `_SRC_HEADER_RE` патча 15a (`^Source:`) не находил первый чанк каждого подзапроса, начинающийся с пробела: его текст попадал под номер предыдущего URL. В новом сборщике заголовок допускает ведущие пробелы; метрики базы пересчитаны тем же разбором (чанков в контексте 47 вместо 43 по фазе 0).

### R-0.1–0.3
`name.*` матчит только `name.<суффикс>` и `www.` (без поддоменов): `docs.aws.amazon.com`, `aws.amazon.com` — не deny; `amazon.de`, `amazon.co.uk`, `pinterest.co.uk` — deny; вместо `netlify.app` — `dreamy-noether-22777e.netlify.app`; `OLD_BEFORE["postgresql"] = 14` (документация ниже 14 — старый маркер). Тесты в `test_profiles.py`, `test_source_meta.py`.

### Проверка и деплой
Тесты 810 passed / 4 skipped (было 774), ruff и mypy чистые; патчи 17a–17h применяются и идемпотентны (повторный запуск в образе: «Already applied», чтобы это сохранить, вспомогательный код 17b вставлен после блока 15a, а ветка 17h — перед веткой 15c). Образы `0.3.15` / `0.6.13` запушены; `helm upgrade --reset-then-reuse-values` (не `--reuse-values`; секреты остаются из ранее заданных значений), revision **37**, поды Ready.
Смоук E1 `buwhkabu`: 65,5 с, один `## References`, в `trace.json` заголовки `[n] Source: … | Tier | Type [| Version]`, `context_stats` (до 41 чанка / 14 URL / 43 784 симв. → 34 / 14 / 32 605; дубли абзацев 47 → 0; лимит на URL 7; максимум на URL 8 → 4), `dropped_old_versions: []`.

### Живые прогоны (12, строго по одному, 21:05–21:25)
- E1 k1 `3rucvqsy` (49 с): `outputs/2026-10-16/21-05_DPDK_rte_ring_ring_buffer_architecture_lock-free_3rucvqsy/`
- E2 k1 `i7ojirdg` (57 с): `outputs/2026-10-16/21-06_Linux_io_uring_kernel_architecture_submission_and_i7ojirdg/`
- E3 k1 `2i2retod` (56 с): `outputs/2026-10-16/21-06_Raft_consensus_protocol_log_replication_leader_2i2retod/`
- E4 k1 `3xddngls` (61 с): `outputs/2026-10-16/21-08_STM32_hardware_SPI_controller_specification_CR1CR2_3xddngls/`
- E5 k1 `soeaeujv` (340 с): `outputs/2026-10-16/21-13_Linux_io_uring_kernel_architecture_submission_and_soeaeujv/`
- E6 k1 `y5ki2x73` (61 с): `outputs/2026-10-16/21-14_PostgreSQL_WAL_internals_record_format_LSN_y5ki2x73/`
- E1 k2 `b4sz52qh` (46 с): `outputs/2026-10-16/21-15_DPDK_rte_ring_ring_buffer_architecture_lock-free_b4sz52qh/`
- E2 k2 `dzbtxzca` (56 с): `outputs/2026-10-16/21-16_Linux_io_uring_kernel_architecture_submission_and_dzbtxzca/`
- E3 k2 `ky46cxqz` (53 с): `outputs/2026-10-16/21-17_Raft_consensus_protocol_log_replication_leader_ky46cxqz/`
- E4 k2 `rraa5ork` (61 с): `outputs/2026-10-16/21-18_STM32_hardware_SPI_controller_specification_CR1CR2_rraa5ork/`
- E5 k2 `f5psrnvy` (346 с): `outputs/2026-10-16/21-24_Linux_io_uring_kernel_architecture_submission_and_f5psrnvy/`
- E6 k2 `32uaf3rp` (64 с): `outputs/2026-10-16/21-25_PostgreSQL_WAL_internals_record_format_LSN_32uaf3rp/`

#### context_metrics: база волны 2 → после (среднее по теме)
Колонки как в PW-0.4. Если не оговорено, база пересчитана парсером с учётом ведущего пробела.

База:

| run | topic | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| mean (2) | E1 | 12.5 | 47.0 | 49016.5 | 42.2 | 9.8 | 36.9 | 6.0 | 61.2 | 0.9 | 9.1 | 0.0 | 0.0 | 12.0 | 65.0 | 9.5 | 2/2 |
| mean (2) | E2 | 16.0 | 47.0 | 49017.0 | 22.4 | 15.1 | 60.5 | 1.0 | 52.1 | 0.0 | 7.4 | 0.0 | 14.1 | 0.0 | 13.0 | 6.0 | 2/2 |
| mean (2) | E3 | 16.5 | 47.5 | 49015.0 | 0.0 | 6.4 | 93.6 | 0.0 | 0.0 | 6.4 | 0.0 | 6.8 | 48.3 | 0.0 | 17.0 | 8.0 | 2/2 |
| mean (2) | E4 | 13.0 | 47.5 | 49016.5 | 0.0 | 5.8 | 91.8 | 2.0 | 0.5 | 26.9 | 0.0 | 3.5 | 39.0 | 0.0 | 15.0 | 10.0 | 2/2 |
| mean (3) | E5 | 38.3 | 245.7 | 251943.7 | 15.7 | 24.6 | 56.9 | 8.3 | 43.9 | 6.0 | 5.9 | 0.7 | 17.3 | 0.0 | 82.3 | 9.7 | 3/18 |
| mean (2) | E6 | 16.5 | 45.0 | 49023.0 | 9.3 | 11.2 | 72.7 | 2.5 | 11.4 | 11.2 | 0.0 | 0.0 | 51.5 | 1.5 | 17.5 | 8.0 | 2/2 |

После (по прогонам и среднее):

| run | topic | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3rucvqsy | E1 | 14 | 39 | 37151 | 27.1 | 8.8 | 62.7 | 1 | 37.2 | 3.1 | 11.5 | 0.0 | 10.5 | 3 | 4 | 4 | 0/1 |
| i7ojirdg | E2 | 9 | 34 | 32450 | 8.7 | 42.5 | 48.8 | 0 | 31.2 | 13.7 | 9.0 | 0.0 | 13.2 | 0 | 3 | 4 | 0/1 |
| 2i2retod | E3 | 16 | 45 | 46305 | 0.0 | 9.5 | 90.5 | 0 | 0.0 | 9.5 | 0.0 | 8.7 | 42.8 | 0 | 3 | 4 | 0/1 |
| 3xddngls | E4 | 12 | 32 | 30965 | 0.6 | 3.8 | 88.0 | 3 | 0.0 | 18.0 | 0.0 | 20.2 | 26.6 | 0 | 3 | 4 | 0/1 |
| soeaeujv | E5 | 30 | 180 | 171260 | 15.2 | 20.5 | 57.9 | 11 | 41.5 | 4.1 | 1.8 | 2.5 | 13.4 | 0 | 12 | 4 | 0/6 |
| y5ki2x73 | E6 | 15 | 41 | 41489 | 15.0 | 0.0 | 85.0 | 0 | 22.7 | 0.0 | 0.0 | 0.0 | 60.6 | 4 | 3 | 4 | 0/1 |
| b4sz52qh | E1 | 11 | 32 | 32412 | 44.2 | 6.4 | 49.4 | 0 | 56.2 | 0.0 | 9.6 | 0.0 | 0.0 | 3 | 2 | 4 | 0/1 |
| dzbtxzca | E2 | 13 | 39 | 37511 | 10.2 | 41.9 | 47.9 | 0 | 25.4 | 11.0 | 10.7 | 0.0 | 32.7 | 0 | 7 | 4 | 0/1 |
| ky46cxqz | E3 | 17 | 43 | 46435 | 0.0 | 4.7 | 95.3 | 0 | 4.7 | 0.0 | 0.0 | 8.9 | 36.0 | 0 | 1 | 4 | 0/1 |
| rraa5ork | E4 | 17 | 38 | 39358 | 0.0 | 0.9 | 90.9 | 5 | 0.0 | 12.1 | 0.0 | 11.2 | 35.8 | 0 | 4 | 4 | 0/1 |
| f5psrnvy | E5 | 29 | 187 | 180603 | 20.1 | 24.0 | 53.0 | 7 | 43.9 | 6.2 | 8.8 | 4.1 | 5.1 | 0 | 12 | 4 | 0/6 |
| 32uaf3rp | E6 | 18 | 44 | 44376 | 17.4 | 0.0 | 82.6 | 0 | 21.6 | 0.0 | 0.0 | 0.0 | 53.5 | 4 | 4 | 4 | 0/1 |
| **mean** (2) | E1 | **12.5** | **35.5** | **34781.5** | **35.7** | **7.6** | **56.0** | **0.5** | **46.7** | **1.6** | **10.6** | **0.0** | **5.2** | **3.0** | **3.0** | **4.0** | **0/2** |
| **mean** (2) | E2 | **11.0** | **36.5** | **34980.5** | **9.4** | **42.2** | **48.3** | **0.0** | **28.3** | **12.3** | **9.8** | **0.0** | **23.0** | **0.0** | **5.0** | **4.0** | **0/2** |
| **mean** (2) | E3 | **16.5** | **44.0** | **46370.0** | **0.0** | **7.1** | **92.9** | **0.0** | **2.4** | **4.8** | **0.0** | **8.8** | **39.4** | **0.0** | **2.0** | **4.0** | **0/2** |
| **mean** (2) | E4 | **14.5** | **35.0** | **35161.5** | **0.3** | **2.4** | **89.5** | **4.0** | **0.0** | **15.1** | **0.0** | **15.7** | **31.2** | **0.0** | **3.5** | **4.0** | **0/2** |
| **mean** (2) | E5 | **29.5** | **183.5** | **175931.5** | **17.6** | **22.2** | **55.5** | **9.0** | **42.7** | **5.2** | **5.3** | **3.3** | **9.2** | **0.0** | **12.0** | **4.0** | **0/12** |
| **mean** (2) | E6 | **16.5** | **42.5** | **42932.5** | **16.2** | **0.0** | **83.8** | **0.0** | **22.1** | **0.0** | **0.0** | **0.0** | **57.0** | **4.0** | **3.5** | **4.0** | **0/2** |

Первые 10 источников в паре (общих из 10 / совпадение порядка с начала):

```
base:
E1 h7az3u6r/zxnso2zv: общих 6 из 10, совпадение порядка с начала 0
E2 2shfts2m/erinejiw: общих 6 из 10, совпадение порядка с начала 0
E3 2k6s344w/gvnmiz4a: общих 1 из 10, совпадение порядка с начала 0
E4 ezvqh5zl/kalaf62y: общих 5 из 10, совпадение порядка с начала 1
E5 jlljm3qk/pkt5h43y: общих 3 из 10, совпадение порядка с начала 0
E5 jlljm3qk/76liovmx: общих 1 из 10, совпадение порядка с начала 0
E5 pkt5h43y/76liovmx: общих 3 из 10, совпадение порядка с начала 0
E6 qmo4m4u7/oggkskwq: общих 9 из 10, совпадение порядка с начала 5
after:
E1 3rucvqsy/b4sz52qh: общих 6 из 10, совпадение порядка с начала 3
E2 i7ojirdg/dzbtxzca: общих 3 из 10, совпадение порядка с начала 0
E3 2i2retod/ky46cxqz: общих 5 из 10, совпадение порядка с начала 0
E4 3xddngls/rraa5ork: общих 5 из 10, совпадение порядка с начала 0
E5 soeaeujv/f5psrnvy: общих 3 из 10, совпадение порядка с начала 0
E6 y5ki2x73/32uaf3rp: общих 6 из 10, совпадение порядка с начала 1
```

«Дубли абзацев» в таблице «после» (2–5) считает скрипт на формате с заголовком; ядро вырезало все дубли по своему правилу (`context_stats.after.dup_paragraphs` = 0): разница в обработке первой строки `Content:`.

#### Карточка прогона: база → после (среднее по теме, в скобках число прогонов)
Время — из событий трейса; `plan_s` / `collect_s` / `write_s` — стадии; `max_prompt_tokens` — максимум `prompt_eval_count`; `sources_sections` — число разделов источников; `marks` — пометки валидатора; `must_mention` — %; `nc_patterns` — `must_not_claim`; `cited_n` / `invalid_n` — по `quality.citations`.

| тема | duration_s | plan_s | collect_s | write_s | max_prompt_tokens | chars | has_conclusion | sources_sections | truncated | marks | must_mention | nc_patterns | off_topic | cited_n | invalid_n | sources_ctx |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 база (2) | 62.5 | 6.9 | 9.2 | 46.6 | 14168 | 8804 | 2/2 | 1 | 0/2 | 1.5 | 91.7 | 0 | 0 | 7.5 | 0 | 11.5 |
| E1 после (2) | 46.5 | 4.5 | 7.5 | 34.7 | 10902 | 6884 | 2/2 | 1 | 0/2 | 2.5 | 87.5 | 0 | 0 | 9.5 | 0 | 12.5 |
| E2 база (2) | 59.5 | 9.5 | 6.7 | 43.4 | 13741.5 | 8196 | 2/2 | 1 | 0/2 | 1 | 33.3 | 0 | 0 | 14 | 0 | 15 |
| E2 после (2) | 54.5 | 6.8 | 9.0 | 39.2 | 10206 | 7946 | 2/2 | 1 | 0/2 | 2.5 | 40.0 | 0 | 0 | 9 | 0 | 11 |
| E3 база (2) | 58.5 | 6.9 | 7.2 | 44.6 | 12133 | 9321 | 2/2 | 1 | 0/2 | 2 | 53.3 | 0 | 0 | 16 | 0 | 16.5 |
| E3 после (2) | 53.5 | 5.8 | 6.3 | 41.4 | 11916 | 8854.5 | 2/2 | 1 | 0/2 | 3 | 46.6 | 0 | 0 | 13 | 0 | 16.5 |
| E4 база (2) | 67 | 6.7 | 15.8 | 44.7 | 16308 | 7252.5 | 2/2 | 1 | 0/2 | 12.5 | 84.1 | 0 | 0 | 9 | 0 | 10.5 |
| E4 после (2) | 58.5 | 6.7 | 10.8 | 41.6 | 12519.5 | 7730 | 2/2 | 1 | 0/2 | 11 | 72.7 | 0 | 0 | 10 | 0 | 14.5 |
| E5 база (3) | 527 | 7.9 | 40.2 | 478.7 | 14799 | 35835.3 | 3/3 | 1 | 0/3 | 2 | 57.8 | 1 | 0 | 26 | 0 | 38 |
| E5 после (2) | 341.5 | 2.9 | 21.6 | 316.7 | 14079.5 | 34056.5 | 2/2 | 1 | 0/2 | 1.5 | 56.6 | 1 | 0 | 21 | 0 | 29.5 |
| E6 база (2) | 62 | 6.9 | 5.9 | 49.3 | 14091 | 9558.5 | 2/2 | 1 | 0/2 | 2 | 45.8 | 0 | 0 | 12.5 | 0 | 15 |
| E6 после (2) | 61 | 6.2 | 6.2 | 48.7 | 12392 | 9770.5 | 2/2 | 1 | 0/2 | 0.5 | 62.5 | 0 | 0 | 15 | 0 | 17.5 |

По прогонам:

| run | E | duration_s | plan_s | collect_s | write_s | max_prompt_tokens | chars | has_conclusion | sources_sections | truncated | marks | must_mention | nc_patterns | off_topic | cited_n | invalid_n | sources_ctx |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| h7az3u6r (база) | E1 | 65 | 8.125654 | 8.180632 | 48.996541 | 13600 | 9397 | True | 1 | False | 1 | 91.7 | 0 | 0 | 8 | 0 | 11 |
| zxnso2zv (база) | E1 | 60 | 5.624286 | 10.306868 | 44.229866 | 14736 | 8211 | True | 1 | False | 2 | 91.7 | 0 | 0 | 7 | 0 | 12 |
| 2shfts2m (база) | E2 | 63 | 11.510421 | 7.271644 | 44.024948 | 13472 | 8295 | True | 1 | False | 1 | 33.3 | 0 | 0 | 14 | 0 | 15 |
| erinejiw (база) | E2 | 56 | 7.520481 | 6.222982 | 42.83601 | 14011 | 8097 | True | 1 | False | 1 | 33.3 | 0 | 0 | 14 | 0 | 15 |
| 2k6s344w (база) | E3 | 62 | 7.218416 | 8.667571 | 46.158362 | 12648 | 9516 | True | 1 | False | 1 | 53.3 | 0 | 0 | 17 | 0 | 17 |
| gvnmiz4a (база) | E3 | 55 | 6.568721 | 5.756198 | 43.05425 | 11618 | 9126 | True | 1 | False | 3 | 53.3 | 0 | 0 | 15 | 0 | 16 |
| ezvqh5zl (база) | E4 | 71 | 8.164299 | 16.809012 | 46.1597 | 16666 | 7076 | True | 1 | False | 13 | 86.4 | 0 | 0 | 7 | 0 | 8 |
| kalaf62y (база) | E4 | 63 | 5.266068 | 14.80547 | 43.336502 | 15950 | 7429 | True | 1 | False | 12 | 81.8 | 0 | 0 | 11 | 0 | 13 |
| qmo4m4u7 (база) | E6 | 64 | 7.356388 | 5.484995 | 51.107679 | 14086 | 10012 | True | 1 | False | 2 | 58.3 | 0 | 0 | 12 | 0 | 15 |
| oggkskwq (база) | E6 | 60 | 6.413158 | 6.29463 | 47.453785 | 14096 | 9105 | True | 1 | False | 2 | 33.3 | 0 | 0 | 13 | 0 | 15 |
| jlljm3qk (база) | E5 | 473 | 8.283269 | 21.542258 | 442.993919 | 14613 | 37193 | True | 1 | False | 2 | 60.0 | 2 | 0 | 28 | 0 | 41 |
| pkt5h43y (база) | E5 | 537 | 9.751351 | 74.464917 | 452.530595 | 14236 | 34490 | True | 1 | False | 2 | 53.3 | 1 | 0 | 28 | 0 | 40 |
| 76liovmx (база) | E5 | 571 | 5.709027 | 24.658368 | 540.453234 | 15548 | 35823 | True | 1 | False | 2 | 60.0 | 0 | 0 | 22 | 0 | 33 |
| 3rucvqsy (после) | E1 | 48 | 2.968833 | 9.034062 | 36.41038 | 11591 | 7417 | True | 1 | False | 5 | 83.3 | 0 | 0 | 10 | 0 | 14 |
| i7ojirdg (после) | E2 | 55 | 8.1335 | 9.747811 | 37.700172 | 9866 | 7649 | True | 1 | False | 2 | 53.3 | 0 | 0 | 9 | 0 | 9 |
| 2i2retod (после) | E3 | 55 | 6.444895 | 6.258556 | 42.474204 | 11853 | 8903 | True | 1 | False | 3 | 53.3 | 0 | 0 | 13 | 0 | 16 |
| 3xddngls (после) | E4 | 59 | 7.554545 | 11.975031 | 40.152998 | 11471 | 7271 | True | 1 | False | 8 | 72.7 | 0 | 0 | 9 | 0 | 12 |
| soeaeujv (после) | E5 | 338 | 2.864502 | 17.942506 | 317.023215 | 12843 | 34703 | True | 1 | False | 3 | 60.0 | 0 | 0 | 21 | 0 | 30 |
| y5ki2x73 (после) | E6 | 60 | 6.913247 | 6.428757 | 46.856311 | 12093 | 9401 | True | 1 | False | 1 | 58.3 | 0 | 0 | 13 | 0 | 16 |
| b4sz52qh (после) | E1 | 45 | 5.957021 | 5.92957 | 32.976005 | 10213 | 6351 | True | 1 | False | 0 | 91.7 | 0 | 0 | 9 | 0 | 11 |
| dzbtxzca (после) | E2 | 54 | 5.548294 | 8.309348 | 40.648932 | 10546 | 8243 | True | 1 | False | 3 | 26.7 | 0 | 0 | 9 | 0 | 13 |
| ky46cxqz (после) | E3 | 52 | 5.186444 | 6.251451 | 40.423919 | 11979 | 8806 | True | 1 | False | 3 | 40.0 | 0 | 0 | 13 | 0 | 17 |
| rraa5ork (после) | E4 | 58 | 5.852867 | 9.613837 | 43.053533 | 13568 | 8189 | True | 1 | False | 14 | 72.7 | 0 | 0 | 11 | 0 | 17 |
| f5psrnvy (после) | E5 | 345 | 3.014732 | 25.251756 | 316.42377 | 15316 | 33410 | True | 1 | False | 0 | 53.3 | 2 | 0 | 21 | 0 | 29 |
| 32uaf3rp (после) | E6 | 62 | 5.511768 | 5.963841 | 50.5524 | 12691 | 10140 | True | 1 | False | 0 | 66.7 | 0 | 0 | 17 | 0 | 19 |

Длительность после / база: E1 0,74, E2 0,92, E3 0,91, E4 0,87, E5 0,65, E6 0,98 (критерий 4 — ≤ 1,3).

#### Темы по заданию
- **E1, версии DPDK.** В контексте обоих прогонов остались `doc.dpdk.org/guides/prog_guide/ring_lib.html` (`Version: 26.11.0-rc1`, из Title) и `dpdk.readthedocs.org/en/v16.04/…` с пометкой `16.04 (old)`; `mails.dpdk.org …2014-March…` (mailing-list, `Version: 2014`) и `book-of-gehn …/2020/…` (`Version: 2020`) в `3rucvqsy`; `api-1.7` не было ни в одном из двух. В `dropped_old_versions`: `b4sz52qh` — `guides-21.02/prog_guide/ring_lib.html` → `kept_url` `guides/prog_guide/ring_lib.html` (10 чанков); `3rucvqsy` — пусто. Readthedocs-копия 16.04 осталась (другой хост, `doc_key` не совпал), в отчётах слова `watermark` в `3rucvqsy` встречаются в оговорке «значения не заданы константами».
- **E2/E5, LWN 879724.** Тип по URL решается в каждом контексте заново: E2 k1 `i7ojirdg` — `other` (в чанках нет RFC/patch set), рядом `815491` — `mailing-list`; E2 k2 `dzbtxzca` — `mailing-list`; E5 k1 `soeaeujv` — `mailing-list` во введении и `other` в подотчёте; E5 k2 `f5psrnvy` — так же (оба типа в одном прогоне). Оговорки про RFC/«не влит»/«proposal» в отчётах нет ни в одном из четырёх (поиск по `RFC`, `proposal`, `not merged`, `experimental`). `f5psrnvy` приводит `IORING_REGISTER_TX_CTX`, `IORING_SENDZC_FLUSH`, «1024 contexts» и `IORING_OP_SENDZC` со ссылкой `[5]` (LWN 879724) без оговорки; в `dzbtxzca` и `soeaeujv` цитируются «+200 % к MSG_ZEROCOPY» (`[6]`) и «fixed buffers» без неё.
- **E6, старые версии PostgreSQL.** В обоих прогонах остался `postgresql.org/docs/8.1/runtime-config-wal.html` (`Version: 8.1 (old)`, ярус primary): копии того же документа с `current` в этих контекстах нет, поэтому версия не отброшена — только помечена. `dropped_old_versions` пусто в обоих. Версий PostgreSQL в тексте отчётов нет.
- **E4.** `signalintegrityjournal.com` (статья с перепутанными Mode 2/3) в контекстах обоих прогонов отсутствует; `primary_share` E4 — 0,3 %.

#### Что вырезано ядром (сумма `context_stats.dropped` по прогону)
Старые версии: 10 чанков (только `b4sz52qh`); лимит 4 на URL: 5–61 чанк (E5 — 56–61); дубли абзацев: 4–54; дубли чанков: 1 (`3rucvqsy`); пустые после дедупа: 0; бюджет: 0 (сырой контекст короче 49 152 в каждом прогоне, поэтому «у бюджета» 0/12). Контекст после ядра: E1 ≈ 35 тыс., E2 ≈ 35 тыс., E3 ≈ 46 тыс., E4 ≈ 35 тыс., E6 ≈ 43 тыс. симв. (база ≈ 49 тыс.); E5 — 176 тыс. по шести контекстам (база 252 тыс.).


## 7. Ревью фазы 1 (ревьюер)

Проверено по трейсам: в `f5psrnvy` LWN 879724 идёт в одном прогоне и как `mailing-list` (4 чанка), и как `other`
(2), а в отчёте `IORING_REGISTER_TX_CTX` изложен как API без оговорки; в `y5ki2x73` `postgresql.org/docs/8.1/…` в
контексте с `Version: 8.1 (old)` и в `References`. `must_mention` в среднем на уровне базы (E6 +17, E4 −11, E3 −7 —
при двух прогонах это шум; смотрим в фазе 2, где меняется поиск).

- **R-1.1** Тип источника решается **один раз на прогон** по URL (реестр как карта `source_map` в 15a: первый раз
  считается по title и объединённому тексту всех чанков URL, найденных в прогоне, дальше берётся из реестра), во
  всех контекстах прогона — введение, подтемы, заключение. Тест: два контекста с одним URL — один тип.
- **R-1.2** Модель не замечает `Type: mailing-list`. В заголовке писать явно
  `Type: mailing-list (proposal; may differ from the merged API)`; правило MP-11 оставить. Если в фазе 2 оговорки
  всё равно нет — в волну 3 (проверка), не дальше в промпты.
- **R-1.3** Явный старый маркер (`(old)`: DPDK < 17, PostgreSQL < 14) — чанк **отбрасывается** всегда, а не только при
  наличии новой копии (в `dropped_old_versions` с `kept_url: null`). `doc_key`: алиас `dpdk.readthedocs.*/…` ↔
  `doc.dpdk.org/guides/…`. Тесты.
| 2026-10-16 | рабочий агент | **Фаза 2 (R-1.1–1.3, MP-12, MP-13), частично**: код, тесты, деплой (ядро `0.3.16`, бот `0.6.14`, revision 38) и смоук E4 выполнены; из 12 живых прогонов чистыми вышли 4 (E1–E4 k1): с 21:50 Tavily отвечает HTTP 432 «exceeds your plan's set usage limit», остальные прогоны шли без источников. Прогоны остановлены, нужен лимит Tavily от владельца — «Фаза 2: результаты». |
| 2026-10-16 | ревьюер | Фаза 2 (R-1.1–1.3, MP-12, MP-13): код ✅, revision 38 (ядро 0.3.16, бот 0.6.14); приёмка по прогонам **отложена** — с 21:50 Tavily отвечает HTTP 432 (лимит плана), чистых прогонов 4 из 12 (по одному E1–E4). Замечания **R-2.1, R-2.2** (см. «Ревью фазы 2»). Решение по лимиту Tavily — за владельцем; до него идёт фаза 3 с офлайн-оценкой. |
| 2026-10-16 | ревьюер | Новый ключ Tavily (план Researcher, 1500 запросов) в кластере: revision 39, ядро и бот перезапущены. По решению владельца — облегчённый режим прогонов (раздел 10): фазы 2+3 проверяются одним прогоном на тему, A/B фазы 4 отложен в backlog, приёмка — E1–E4, E6 × 2 + E5 × 1; ≈ 300 запросов на остаток волны. |
| 2026-10-16 | ревьюер | Решение владельца: запись и воспроизведение поиска (раздел 11) — одна запись E1–E6 × 1, дальше вся разработка проверяется воспроизведением без Tavily, живая приёмка — в конце волны. Раздел 10 уточнён разделом 11. |

## 8. Фаза 2: результаты

### Что сделано

- **R-1.1** (`researchlab_context.build_context`, патч 17b): тип URL решается один раз на прогон; реестр `url → type` живёт на обработчике прогона (`websocket._researchlab_types`, как реестр номеров 15a), первый контекст, где URL встретился, решает по title и тексту всех его чанков в этом контексте, остальные берут из реестра. Тест на два контекста (в обе стороны). **R-1.2:** заголовок `Type: mailing-list (proposal; may differ from the merged API)`. **R-1.3:** чанки с явным старым маркером (DPDK < 17, PostgreSQL < 14) отбрасываются всегда (`dropped_old_versions`, `kept_url: null`, если новой копии нет); `doc_key`: `dpdk.readthedocs.*/en/<v>/<path>` = `doc.dpdk.org/guides/<path>`.
- **MP-12** (патчи 18a–18d, `scripts/core_ext/researchlab_search.py`): `skills/researcher.py::_search_relevant_source_urls` для запроса из `headers.pinned_subqueries` ∪ `headers.aspect_subqueries` при непустых `source_tiers.primary_domains` и пустых `query_domains` делает два прохода: `include_domains = primary_domains` (Tavily-ретривер передаёт `query_domains` как `include_domains`; проверено в поде: `include=['st.com']` вернул только `www.st.com` / `community.st.com`, без ограничения — другие домены), затем без ограничения; URL объединяются (primary первыми, без дублей), URL из deny (`host_matches`) отбрасываются до `_get_new_urls` и скрапинга. Остальные запросы — один проход. Планирующий поиск `plan_research` (один запрос Tavily на каждый запуск планирования, патч 18c) входит в счёт. `content.search_stats`: `queries` (на запрос — проходы: `name`, `include_domains`, `tavily_requests`, `urls`; `urls_before_deny`, `urls_after_deny`, `denied` — домены) и итоги `tavily_requests`, `urls_before_deny`, `urls_after_deny`, `by_pass`. `quality.context.primary_share` — в YAML отчёта (смоук: `"primary_share": 0.0039`) и в `runs.quality` (тот же словарь).
- **MP-13** (`app/domain/topic_aspects.py`, `to_gptr_payload`, патч 18e): `headers.aspect_subqueries` — для темы `<компонент>: a, b and c` запросы `<токены компонента> <аспект>`, до 4. Токены компонента — слова части до двоеточия с заглавной буквой, цифрой или `_` (`DPDK rte_ring`, `Linux io_uring`, `Raft`, `STM32 SPI`, `PostgreSQL WAL`), без описательных слов (`ring buffer architecture`), чтобы запрос не превращался в копию темы; `and` делит только последний пункт списка (`submission and completion queue ring buffers` остаётся целым). Без двоеточия аспектов нет. Для hardware вместо двух длинных копий темы — один `headers.pinned_subqueries = ["<токены> reference manual"]` (E4: `STM32 SPI reference manual`, 4 слова). В основном исследовании аспекты вставляются первыми (патч 18e, только если нет `parent_query`, т.е. не в подтемах). `MAX_ITERATIONS` 6 в `values.yaml`.
- Аспекты по темам: E1 `DPDK rte_ring lock-free single/multi producer-consumer mechanics`, `DPDK rte_ring memory barriers`; E2 `Linux io_uring submission and completion queue ring buffers`, `Linux io_uring zero-copy mechanisms`; E3 `Raft log replication`, `Raft leader election`, `Raft split-brain safety guarantees`; E4 `STM32 SPI CR1/CR2 registers`, `… configuration bits`, `… timing diagrams`; E6 четыре (`PostgreSQL WAL record format`, `… LSN`, `… checkpoints`, `… fsync durability guarantees`).

### Проверка и деплой

Тесты 838 passed / 4 skipped (было 810), ruff и mypy чистые; патчи 18a–18e применяются и идемпотентны (повторный запуск в образе). `helm upgrade --reset-then-reuse-values`, revision **38**, поды Ready, образы `0.3.16` / `0.6.14` (откат на 37 не понадобился). Перед деплоем и перед каждым прогоном `running = 0`.

**Смоук E4** (`43orjke4`, 83 с): `search_stats` — 16 запросов Tavily (plan 1, single 7, primary 4, open 4), URL 71 до deny → 62 после (девять URL `youtube.com` / `scribd.com`); подзапросы: три аспекта + `STM32 SPI reference manual` + шесть запросов модели + запрос-тема; deny в контексте 0; `www.st.com` в контексте нет: проход primary вернул `www.st.com`, три URL (`an5543…pdf`, `an5050…pdf`, `STM32H7-Peripheral-…SPI.pdf`) попали в исследование, но скрапер на всех трёх вернул ошибку (`Error processing …`; из кластера и с хоста запрос к PDF на `www.st.com` — таймаут чтения 60 с, `curl`: `HTTP/2 stream … INTERNAL_ERROR`); в контексте `community.st.com` (16 чанков, форум) и `ti.com/lit/sprugp2` (primary). Контекст до бюджета 92 405 симв. → 48 523, по бюджету срезано 17 чанков (бюджет сработал впервые), по лимиту на URL 21, дубли абзацев 32; один `## References`.

### Живые прогоны и ограничение Tavily

Прогоны запускались строго по одному (21:41–21:54). Чистыми вышли четыре: E1 `hgpwhz36`, E2 `2adlxcxa`, E3 `wsd7smfm`, E4 `zjmo5b73` (k1). С 21:50 Tavily отвечает на каждый запрос `HTTP 432 {"error":"This request exceeds your plan's set usage limit"}` (счётчик ключа в `/usage` показывал 766 из 1000 по плану Researcher — действующий предел, по-видимому, ниже). Затронуты: E5 k1 `qqa3vnfk` (14 из 45 поисков вернули 0 URL; две последние подтемы — «Registered Buffers and Files», «Zero-Copy Network Transmission Architecture» — писались без источников; в таблицы не включён), E6 k1 `evvf3saw` (failed, 384 симв.), E1 k2 `tnpmgxsi` (degraded), E2 k2 `56zy7yld`, E3 k2 `3pty6h2l`, E4 k2 `covdqwnx` (failed по длине < 500), E5 k2 `glm2h2bw` и E6 k2 `rovdyvsw` (отчёты без источников, статус `completed`). Дальше прогоны не запускались, чтобы не тратить запросы впустую; эти 8 записей остались в `runs` как есть.

#### context_metrics: база волны 2 → фаза 1 → фаза 2 (среднее по теме; фаза 2 — один прогон k1)

| тема | набор | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | база | 12.5 | 47.0 | 49016.5 | 42.2 | 9.8 | 36.9 | 6.0 | 61.2 | 0.9 | 9.1 | 0.0 | 0.0 | 12.0 | 65.0 | 9.5 | 2/2 |
| E1 | фаза 1 | 12.5 | 35.5 | 34781.5 | 35.7 | 7.6 | 56.0 | 0.5 | 46.7 | 1.6 | 10.6 | 0.0 | 5.2 | 3.0 | 3.0 | 4.0 | 0/2 |
| E1 | фаза 2 | 14.0 | 36.0 | 37087.0 | 29.0 | 11.6 | 59.4 | 0.0 | 39.2 | 11.6 | 15.7 | 0.0 | 11.5 | 0.0 | 4.0 | 4.0 | 0/1 |
| E2 | база | 16.0 | 47.0 | 49017.0 | 22.4 | 15.1 | 60.5 | 1.0 | 52.1 | 0.0 | 7.4 | 0.0 | 14.1 | 0.0 | 13.0 | 6.0 | 2/2 |
| E2 | фаза 1 | 11.0 | 36.5 | 34980.5 | 9.4 | 42.2 | 48.3 | 0.0 | 28.3 | 12.3 | 9.8 | 0.0 | 23.0 | 0.0 | 5.0 | 4.0 | 0/2 |
| E2 | фаза 2 | 16.0 | 52.0 | 48912.0 | 57.9 | 16.9 | 25.2 | 0.0 | 74.2 | 0.0 | 8.3 | 0.0 | 6.5 | 0.0 | 3.0 | 4.0 | 0/1 |
| E3 | база | 16.5 | 47.5 | 49015.0 | 0.0 | 6.4 | 93.6 | 0.0 | 0.0 | 6.4 | 0.0 | 6.8 | 48.3 | 0.0 | 17.0 | 8.0 | 2/2 |
| E3 | фаза 1 | 16.5 | 44.0 | 46370.0 | 0.0 | 7.1 | 92.9 | 0.0 | 2.4 | 4.8 | 0.0 | 8.8 | 39.4 | 0.0 | 2.0 | 4.0 | 0/2 |
| E3 | фаза 2 | 19.0 | 48.0 | 48290.0 | 11.7 | 0.0 | 88.3 | 0.0 | 9.0 | 0.0 | 0.0 | 0.0 | 57.9 | 0.0 | 1.0 | 4.0 | 0/1 |
| E4 | база | 13.0 | 47.5 | 49016.5 | 0.0 | 5.8 | 91.8 | 2.0 | 0.5 | 26.9 | 0.0 | 3.5 | 39.0 | 0.0 | 15.0 | 10.0 | 2/2 |
| E4 | фаза 1 | 14.5 | 35.0 | 35161.5 | 0.3 | 2.4 | 89.5 | 4.0 | 0.0 | 15.1 | 0.0 | 15.7 | 31.2 | 0.0 | 3.5 | 4.0 | 0/2 |
| E4 | фаза 2 | 20.0 | 51.0 | 48555.0 | 0.0 | 7.8 | 92.2 | 0.0 | 0.0 | 7.8 | 0.0 | 71.4 | 17.2 | 0.0 | 8.0 | 4.0 | 0/1 |

Первые 10 источников в паре — для фазы 2 пары нет (один чистый прогон на тему); база и фаза 1:

```
база E1 h7az3u6r/zxnso2zv: общих 6/10, порядок с начала 0
база E2 2shfts2m/erinejiw: общих 6/10, порядок с начала 0
база E3 2k6s344w/gvnmiz4a: общих 1/10, порядок с начала 0
база E4 ezvqh5zl/kalaf62y: общих 5/10, порядок с начала 1
база E5 jlljm3qk/pkt5h43y: общих 3/10, порядок с начала 0
база E5 jlljm3qk/76liovmx: общих 1/10, порядок с начала 0
база E5 pkt5h43y/76liovmx: общих 3/10, порядок с начала 0
база E6 qmo4m4u7/oggkskwq: общих 9/10, порядок с начала 5
фаза 1 E1 3rucvqsy/b4sz52qh: общих 6/10, порядок с начала 3
фаза 1 E2 i7ojirdg/dzbtxzca: общих 3/10, порядок с начала 0
фаза 1 E3 2i2retod/ky46cxqz: общих 5/10, порядок с начала 0
фаза 1 E4 3xddngls/rraa5ork: общих 5/10, порядок с начала 0
фаза 1 E5 soeaeujv/f5psrnvy: общих 3/10, порядок с начала 0
фаза 1 E6 y5ki2x73/32uaf3rp: общих 6/10, порядок с начала 1
```

#### Карточка: база → фаза 1 → фаза 2

| тема | набор | duration_s | plan_s | collect_s | write_s | max_prompt_tokens | chars | has_conclusion | sources_sections | truncated | marks | must_mention | nc_patterns | off_topic | cited_n | invalid_n |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | база (2) | 62.5 | 6.9 | 9.2 | 46.6 | 14168 | 8804 | 2/2 | 1 | 0/2 | 1.5 | 91.7 | 0 | 0 | 7.5 | 0 |
| E1 | фаза 1 (2) | 46.5 | 4.5 | 7.5 | 34.7 | 10902 | 6884 | 2/2 | 1 | 0/2 | 2.5 | 87.5 | 0 | 0 | 9.5 | 0 |
| E1 | фаза 2 (1) | 58 | 7.8 | 12.3 | 38.5 | 11484 | 7867 | 1/1 | 1 | 0/1 | 3 | 58.3 | 0 | 0 | 10 | 0 |
| E2 | база (2) | 59.5 | 9.5 | 6.7 | 43.4 | 13741.5 | 8196 | 2/2 | 1 | 0/2 | 1 | 33.3 | 0 | 0 | 14 | 0 |
| E2 | фаза 1 (2) | 54.5 | 6.8 | 9.0 | 39.2 | 10206 | 7946 | 2/2 | 1 | 0/2 | 2.5 | 40.0 | 0 | 0 | 9 | 0 |
| E2 | фаза 2 (1) | 78 | 8.8 | 19.9 | 49.9 | 14866 | 9435 | 1/1 | 1 | 0/1 | 1 | 46.7 | 0 | 0 | 12 | 0 |
| E3 | база (2) | 58.5 | 6.9 | 7.2 | 44.6 | 12133 | 9321 | 2/2 | 1 | 0/2 | 2 | 53.3 | 0 | 0 | 16 | 0 |
| E3 | фаза 1 (2) | 53.5 | 5.8 | 6.3 | 41.4 | 11916 | 8854.5 | 2/2 | 1 | 0/2 | 3 | 46.6 | 0 | 0 | 13 | 0 |
| E3 | фаза 2 (1) | 79 | 6.6 | 29.8 | 42.9 | 12601 | 9100 | 1/1 | 1 | 0/1 | 1 | 73.3 | 0 | 0 | 14 | 0 |
| E4 | база (2) | 67 | 6.7 | 15.8 | 44.7 | 16308 | 7252.5 | 2/2 | 1 | 0/2 | 12.5 | 84.1 | 0 | 0 | 9 | 0 |
| E4 | фаза 1 (2) | 58.5 | 6.7 | 10.8 | 41.6 | 12519.5 | 7730 | 2/2 | 1 | 0/2 | 11 | 72.7 | 0 | 0 | 10 | 0 |
| E4 | фаза 2 (1) | 63 | 5.5 | 13.1 | 45.0 | 15959 | 8626 | 1/1 | 1 | 0/1 | 7 | 59.1 | 1 | 0 | 11 | 0 |

#### Поиск по прогонам фазы 2 (чистые прогоны)

`collect_s` — стадия «сбор» по событиям трейса (поиск, скрапинг, сжатие, все подзапросы). Граница по Tavily — 2 × (6 + аспекты + pinned).

| run | E | collect_s | plan_s | tavily запросов | по проходам | URL до/после deny | аспекты в подзапросах | pinned (слов) | граница 2×(6+аспекты+pinned) |
|---|---|---|---|---|---|---|---|---|---|
| hgpwhz36 | E1 | 12.3 | 7.8 | 12 | {'plan': 1, 'single': 7, 'primary': 2, 'open': 2} | 55/55 | 2/2 | [] | 16 |
| 2adlxcxa | E2 | 19.9 | 8.8 | 12 | {'plan': 1, 'single': 7, 'primary': 2, 'open': 2} | 53/50 | 2/2 | [] | 16 |
| wsd7smfm | E3 | 29.8 | 6.6 | 14 | {'plan': 1, 'single': 7, 'primary': 3, 'open': 3} | 65/64 | 3/3 | [] | 18 |
| zjmo5b73 | E4 | 13.1 | 5.5 | 14 | {'plan': 1, 'single': 5, 'primary': 4, 'open': 4} | 61/56 | 3/3 | [4] | 20 |

Длительность сбора ≤ 60 с: 12–30 с (E1 12,3; E2 19,9; E3 29,8; E4 13,1). Запросов Tavily 12–14 на `research_report` (в фазе 1 их было около 8), в границе 16–20. Аспекты присутствуют в списке подзапросов всех четырёх прогонов (2/2, 2/2, 3/3, 3/3), pinned E4 — 4 слова.

#### Отдельно

- **E4** `zjmo5b73`: чанков `www.st.com` нет, `primary_share` 0 %; в контексте 16 чанков `community.st.com` (форум, 71,4 % по типу); причина — скрапинг PDF st.com (см. смоук), остаётся для фазы 3.
- **E2** `2adlxcxa`: LWN 879724 — `Type: mailing-list (proposal; may differ from the merged API)`, цитируется в отчёте; слов `RFC`, `proposal`, «не влит», `may differ` в тексте отчёта нет. **E5** `qqa3vnfk` (частичный): тот же заголовок во всех контекстах прогона (R-1.1), оговорки в тексте нет; LWN 976836 с тем же типом.
- **E1** `hgpwhz36`: в `dropped_old_versions` шесть записей: `api-1.8/rte__ring_8h`, `api-2.2/structrte__ring`, `api-21.05/structrte__ring`, `api-1.7/structrte__ring` (`kept_url` — `doc.dpdk.org/api/…`), `dpdk.readthedocs.org/en/v16.04/…` и `dpdk.readthedocs.io/en/v1.8.0/…` (`kept_url` — `doc.dpdk.org/guides/prog_guide/ring_lib.html`, алиас R-1.3). Остались: `doc.dpdk.org/guides/prog_guide/ring_lib.html` (`Version: 26.11.0`), `mails.dpdk.org …2014-March…` (mailing-list), `book-of-gehn …/2020/…`.
- **E6**: чистого прогона нет, `postgresql.org/docs/current` в контексте проверить не на чем.


## 9. Ревью фазы 2 (ревьюер)

По четырём чистым прогонам (по одному на тему — выводов о `must_mention` не делаю: E1 91,7 → 58,3, E3 53,3 → 73,3,
шум одного прогона): `primary_share` E2 9 → 58 %, E3 0 → 12 %; deny в контексте 0; аспекты темы в подзапросах есть;
сбор 12–30 с; Tavily 12–14 запросов на `research_report` (было ≈ 8). На E4 проход по primary (`st.com`) принёс
форум `community.st.com` — 71 % контекста — а PDF `st.com` не скрапятся (HTTP/2 INTERNAL_ERROR).

- **R-2.1** Проход по primary оставляет только URL с ярусом `primary` (форум на домене вендора из этого прохода
  отбрасывается; из открытого прохода он может прийти на общих основаниях). Счётчик в `search_stats`.
- **R-2.2** Отказ поиска не должен давать «отчёт без источников» со статусом `completed` (8 записей 21:51–21:53):
  ошибки Tavily (432, 429, 401, 5xx) — отдельная причина в трейсе; если у прогона нет ни одного источника в
  контексте — ядро шлёт `no_sources: …` и останавливается до записи (как `no_subtopics`), бот — `failed` с текстом
  «Поиск не дал источников (лимит или ошибка поиска). Повторите позже.»; подтема detailed без источников —
  пропускается (в трейсе), а не пишется из головы.
- **Лимит Tavily** — вопрос владельцу: поднять лимит или докупить кредиты. Двухпроходный поиск и `MAX_ITERATIONS` 6
  тратят ≈ 1,6× запросов `research_report`, detailed ≈ 45–50.

## 10. Режим прогонов до конца волны (решение владельца 2026-10-16)

- **Фазы 2 и 3 — один замер:** после деплоя фазы 3 — E1–E4, E6 × 1 и E5 × 1 (detailed). Перепрогон фазы 2 отдельно
  не делается (4 чистых прогона фазы 2 уже есть).
- **Офлайн, без Tavily:** фильтр мусора — на `evals/mp22_label_sheet.md`; скрапер — на страницах, скачанных напрямую
  по URL из `source_map` базы.
- **Метрики контекста** (`context_metrics`) — главная мера по фазам; `must_mention` по фазам — среднее по всем темам,
  по теме — только на приёмке.
- **Фаза 4** (A/B `advanced`, `tavily_extract`) — в backlog, не в этой волне.
- **Фаза 5 (приёмка):** E1–E4, E6 × 2 (пара — для критерия 2) + E5 × 1; слепая ручная сверка ревьюера: база
  против итога.
- Бюджет: ≈ 110 запросов на фазы 2+3, ≈ 180 на приёмку.

## 11. Запись и воспроизведение поиска (решение владельца 2026-10-16)

- **`SEARCH_CACHE=off|record|replay`** (env ядра, явно в `values.yaml`, по умолчанию `off`). `record`: живой прогон
  сохраняет подзапросы планировщика (включая pinned и аспекты), ответы Tavily (по ключу: запрос, `include_domains`,
  глубина) и скачанные страницы (по URL) в `outputs/search_cache/<run_id>/`. `replay <run_id>`: подзапросы, поиск и
  страницы читаются из записи, Tavily и сеть не вызываются (промах — ошибка с ключом, не живой запрос); сборка
  контекста, фильтры, порог и запись отчёта работают заново.
- **Запись один раз:** E1–E4, E6 × 1 и E5 × 1 текущим кодом с `record` (≈ 110 запросов).
- **Фаза 3 и дальнейшие правки** — сравнение воспроизведением «до правки / после» на тех же записях (Tavily 0).
- **Живая приёмка** в конце волны — как в разделе 10 (≈ 180 запросов): детерминизм выдачи и живой поиск.
- Воспроизведение не проверяет поиск (MP-12, MP-13) — это делает живая приёмка.
| 2026-10-16 | рабочий агент | **Фаза 3 (по §11)**: `SEARCH_CACHE=off/record/replay` в ядре (запись и воспроизведение поиска без Tavily), запись E1–E4, E6, E5 × 1 на новом ключе (117 запросов), MP-15 (скрапер, фильтр мусора), PDF-скрапер ядра, SIMILARITY_THRESHOLD 0.70; ядро `0.3.18`, бот `0.6.15`; воспроизведение шести записей при 0.35 / 0.55 / 0.70. Тесты 885 passed / 4 skipped. Подробности — «Фаза 3: результаты». |
| 2026-10-16 | ревьюер | Фаза 3 (R-2.1/R-2.2, SEARCH_CACHE, MP-15, PDF, MP-22) ✅ с замечаниями **R-3.1–R-3.3** (см. «Ревью фазы 3»): diff кэша, фильтра, патча 20c проверен; тесты — по отчёту агента (885 passed / 4 skipped). **Порог `SIMILARITY_THRESHOLD` возвращается к 0,35** (R-3.1). Следующая — фаза 5 (живая приёмка), фаза 4 — в backlog. |


## 12. Фаза 3: результаты

### Запись и воспроизведение поиска (`SEARCH_CACHE`, §11)

- **Режимы.** Env ядра `SEARCH_CACHE=off|record|replay` (ConfigMap `searchCache`, в `values.yaml` — `off`; шаблон ConfigMap и контрольная сумма конфига в Deployment ядра: смена режима перезапускает под). Запись называется `run_id` бота: бот кладёт его в `headers.run_id` payload; воспроизведение называет запись полем `headers.search_replay` (`ResearchRequest.search_replay`, `scripts/cli_research.py --replay <run_id>`) или env `SEARCH_REPLAY_RUN`. Режим переключается `helm upgrade --reset-then-reuse-values --set config.searchCache=record|replay|off`. Модуль — `scripts/core_ext/researchlab_cache.py` (патчи 21a–21h), состояние на весь процесс (прогон один за раз).
- **Что пишется** в `outputs/search_cache/<run_id>/`: `search.json` (ответы Tavily; ключ — sha1 от запроса, `include_domains`, глубины, `max_results`, `topic`; вместе с причиной ошибки), `subqueries.json` (подзапросы планировщика с pinned и аспектами; ключ — запрос, `parent_query`, тип отчёта), `subtopics.json` (подтемы detailed; ключ — тема), `urls.json` (**URL, которые подзапрос получил на скрапинг, в порядке после перемешивания и фильтра `visited`**), `pages/<md5(url)>.json` (сырой ответ страницы или PDF: статус, `content-type`, кодировка, байты base64; таймауты и ошибки записываются как ошибки), `results/<md5(url)>.json` (результат скраперов вне сессии — arxiv), `meta.json`. Ключ, вызванный несколько раз, хранит все ответы по порядку.
- **Воспроизведение:** Tavily и сеть не вызываются; промах — `CacheMiss` с видом и ключом (вызывающий код часто проглатывает исключения, поэтому промахи копятся в `misses()` и попадают в текст `no_sources`); при запуске без записи — `type: error` с `search cache: …`. Заново работают: LLM (писатель, секции, заключение), эмбеддинги (Ollama), сборка контекста, фильтры, порог, запись отчёта. В воспроизведении не работает планирующий LLM подзапросов (берётся запись) и поисковый слой MP-12/MP-13.
- **Почему `urls.json`.** Первый смоук (`yxbottxz` → `4ervvemq`): тот же `source_map` (19 URL), но контекст 48 561 против 44 808 симв. Подзапросы идут параллельно, URL получает тот, кто первым дошёл до `_get_new_urls`, а новые URL перемешиваются; от этого зависит, под какой подзапрос и в каком порядке фильтруется страница. После записи этого списка (патч 21h) смоук `py2dykfv` → воспроизведения `rowkk25p`, `fjctgnit`: **`source_map`, `content.context` и `context_stats` идентичны** при неизменном коде (запись против воспроизведения и воспроизведение против воспроизведения). Старые записи без `urls.json` воспроизводятся по ответам поиска.
- **Тесты** (`tests/test_search_cache.py`, 17): запись → воспроизведение даёт те же ответы без живого вызова; промах — ошибка с ключом (другой запрос / `include_domains` / `max_results`); несколько ответов на ключ; подзапросы и подтемы; страницы (в т.ч. ошибки и двоичные); результат вне сессии; выбор записи; воспроизведение без записи; весь метод поиска (запись → воспроизведение, другое перемешивание); патчи 21b–21g применяются и идемпотентны.

### Записи (текущий код до MP-15, `SEARCH_CACHE=record`, ядро `0.3.17`, строго по одному)

| тема | run_id записи | время, с | запросов Tavily | URL в контексте | размер записи |
|---|---|---|---|---|---|
| E1 | `22stxiz7` | 69 | 12 | 18 | 5,7 МБ |
| E2 | `z3x5q3s6` | 63 | 12 | 19 | 4,1 МБ |
| E3 | `zno4ycg4` | 69 | 14 | 18 | 12,6 МБ |
| E4 | `3owymbpk` | 70 | 16 | 18 | 8,5 МБ |
| E5 | `x65ytglz` | 404 | 47 | 41 | 7,5 МБ |
| E6 | `iwgbyxla` | 64 | 16 | 20 | 4,8 МБ |

Всего 117 запросов (по `search_stats.tavily_requests`), ошибок Tavily нет, пустых поисков нет; ещё 24 запроса — два смоука (`yxbottxz`, `py2dykfv`). `/usage` ключа: до записей 0, после воспроизведений 63 из 1000 (счётчик, судя по всему, отстаёт от `search_stats`: 141 запрос в трейсах). Воспроизведения: `search_stats.tavily_requests` = 0 во всех прогонах. Пути: `outputs/search_cache/<run_id>/`.

**Помеченные записи `runs`** (не удалены): восемь прогонов 21:51–21:53 при исчерпанном лимите Tavily — `tnpmgxsi` (degraded), `56zy7yld`, `3pty6h2l`, `covdqwnx`, `evvf3saw` (failed по длине), `qqa3vnfk` (E5, частичный: две подтемы без источников), `glm2h2bw`, `rovdyvsw` (completed при пустом контексте). Не использовать как базу.

### R-2.1, R-2.2 (коммит `e7ae0f7`)
Проход по primary оставляет только URL яруса primary (форум на домене вендора из него отбрасывается; счётчик `not_primary` в проходе и в `search_stats.by_pass`). Причина ошибки Tavily (432/433, 429, 401/403, 5xx, таймаут) — `search_stats.errors`; `last_error` ретривера (патч 19a). Если у исследования нет ни одного источника — `type: error`, `no_sources: …` (BasicReport, начальное исследование detailed, все подтемы пропущены), подтема detailed без источников пропускается (`content.subtopics_skipped` в трейсе). Бот: `failed`, «Поиск не дал источников (лимит или ошибка поиска). Повторите позже.». Тесты: `test_core_search.py` (классификация, `has_sources`, `stop_no_sources`, пропуск подтемы и остановка при всех пропущенных, патчи 19a–19f), `test_runner.py`.

### MP-15 (гигиена скрапинга)

- **Скрапер bs** (патчи 20a–20b, `researchlab_scrape.py`): `h1–h4` → строки `#`…`####`; убраны `aside`, `form`, `button`, `iframe`, `noscript`, `nav`/`header`/`footer`, `role` навигации, блоки с классом/идентификатором cookie / consent / gdpr / breadcrumb / sidebar / skip-link / navbar / newsletter; один блок — одна строка (встроенные теги больше не разрывают строки), ячейки таблиц через ` | `; короткая простая строка (≤ 40 симв., ≤ 4 слов, без кода), повторяющаяся 3+ раза, оставлена один раз. `<title>` остаётся в дереве для `extract_title`.
- **Фильтр мусорных чанков** (`researchlab_context.junk_reason`, после дедупа, до бюджета; отброшенное — `context_stats.dropped.junk` и `junk_by_rule`; если фильтр убирает всё — возвращается как было). Правила и пороги — константы с тестами (`test_mp15.py`): `empty` (< 80 симв. текста), `numbered_listing` (≥ 8 строк; доля строк-номеров ≥ 0,35, либо ≥ 0,27 и ≥ 12 подряд идущих номеров), `page_chrome` (≥ 8 строк, доля «служебных» строк — Skip to content, Home, Contact, Subscribe, «You signed in…» — ≥ 0,35), `page_stub` (< 400 симв., ≥ 8 строк, средняя строка < 25), `doxygen_reference` («File/Class/Struct Reference» без ни одного предложения ≥ 50 симв.), `comment_thread` (≥ 2 «Posted <дата>» или «[Link]»), `breadcrumb_header` (хлебные крошки в первых 120 симв. и нет предложений), `footer_boilerplate` (≥ 4 слов подвала), `link_list` (≥ 5 URL и ≤ 1 предложение), `fragmented_text` (≥ 15 строк, ≥ 60 % строк ≤ 2 слов).
- **Офлайн-оценка на листе MP-22** (`scripts/mp15_eval.py labels`; 102 чанка, полный текст чанка берётся из контекста прогона): правила убирают **13 из 37 «мусор»** и теряют **2 из 65 «по теме»** (№ 59 и № 60; обе — тот же URL, что и № 57 / № 58 с меткой «мусор»: `learningaboutelectronics` и листинг `Teacup_Firmware`, т.е. шум разметки).

| правило | «мусор» убрано | «по теме» потеряно |
|---|---|---|
| `page_stub` | 3 | 0 |
| `numbered_listing` | 3 | 1 |
| `doxygen_reference` | 2 | 0 |
| `page_chrome` | 2 | 1 |
| `empty` | 2 | 0 |
| `comment_thread` | 1 | 0 |
| **все** | **13 из 37** | **2 из 65** |

  Цель «убрано ≥ половины» (19 из 37) правилами не достигнута: оставшиеся 24 — в основном обычный текст соседних тем (curl, Java `Queue`, описания соседних протоколов) и сомнительные метки `мусор (?)`; структурно они от полезного не отличаются. Вместе с порогом сходства (максимум по подзапросам < 0,70) убирается 19 из 37, теряется 5 из 65; при < 0,65 — 16 и 2; при < 0,72 — 22 и 8.
- **Офлайн-оценка скрапера** (`scripts/mp15_eval.py scraper`, страницы из `source_map` шести прогонов базы k1 E1–E6 скачаны напрямую, ≤ 2 параллельно, таймаут 30 с; PDF и deny пропущены; 3 страницы не скачались): pages 88: chars old 1493124 new 1225565; lines old 61057 new 21877; service lines old 47217 (77 %) new 6927 (32 %); headings in new text 1502; failed downloads 3. Служебной считается строка не-заголовок ≤ 3 слов и < 30 симв. Страница doxygen `doc.dpdk.org/api/rte__ring_8h.html`: заголовки нового текста — `## Function Documentation`, `## ◆ rte_ring_get_memsize()`, `## ◆ rte_ring_init()`, `## ◆ rte_ring_free()`, `## ◆ rte_ring_create()` … (в счёте «заголовков» участвуют и строки `#include …` — они начинаются с `#`).

### PDF
- **Ошибка в ядре.** `PyMuPDFScraper.scrape()` возвращал `str(doc)`, а `Scraper` распаковывает `(content, image_urls, title)`: **каждый PDF падал** с `too many values to unpack (expected 3)` (проверено на `raft.github.io/raft.pdf` и `ti.com/lit/ds/symlink/lm358.pdf` в образе `0.3.17`). Патч 20c: текст страниц с `# Page N`, заголовок из метаданных, таймаут (10, 60) с вместо 5 с, лимит 30 МБ (`PDF_MAX_MB`), не более 60 страниц и 150 000 симв. (`PDF_MAX_PAGES`, `PDF_MAX_CHARS`: эмбеддинги считаются по всем кускам по 1000 симв. для каждого подзапроса). После патча: Raft — 91 471 симв., TI — 110 315 симв. Справочник на 1700 страниц (RM0090) в 60 страниц не помещается — нужен отбор страниц; не делал.
- **`www.st.com`.** Не скачивается ни с хоста, ни из пода: TCP и TLS проходят за 0,4 с, дальше на любой запрос (в том числе главная страница, HTTP/1.1, User-Agent браузера, `Accept`) 0 байт ответа до таймаута; по HTTP/2 — `INTERNAL_ERROR`; другие хосты (`ti.com`) отвечают. Это защита сайта от ботов — не обходил. В записи E4 (`3owymbpk`) страниц `www.st.com` нет: Tavily в этот раз вернул `wiki.st.com` (таймаут при скачивании, записан как ошибка), PDF не вернул.

### MP-22: порог сходства
Было: `SIMILARITY_THRESHOLD` 0,35 (ключ в ConfigMap, по умолчанию шаблона и в `values.yaml`); применяется в `context/compression.py::ContextCompressor` (`EmbeddingsFilter`) к каждому куску по 1000 симв. страницы против подзапроса, значение читается как строка из env. Стало: 0,70 явно в `values.yaml` (выше 0,70 не было).

**Воспроизведение шести записей с одним и тем же кодом (ядро `0.3.18`) при трёх значениях порога** (запись — живой прогон при 0,35 и коде `0.3.17`; Tavily 0):

| тема | набор | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | запись (до) | 18.0 | 40.0 | 43206.0 | 30.9 | 5.4 | 63.7 | 0.0 | 42.5 | 5.4 | 35.2 | 0.0 | 9.9 | 0.0 | 7.0 | 4.0 | 0/1 |
| E1 | replay 0.35 | 13.0 | 33.0 | 36772.0 | 18.5 | 0.0 | 81.5 | 0.0 | 34.2 | 0.0 | 37.5 | 0.0 | 16.7 | 0.0 | 9.0 | 4.0 | 0/1 |
| E1 | replay 0.55 | 13.0 | 33.0 | 36772.0 | 18.5 | 0.0 | 81.5 | 0.0 | 34.2 | 0.0 | 37.5 | 0.0 | 16.7 | 0.0 | 9.0 | 4.0 | 0/1 |
| E1 | replay 0.70 | 6.0 | 6.0 | 7616.0 | 0.0 | 0.0 | 100.0 | 0.0 | 0.0 | 0.0 | 100.0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 | 0/1 |
| E2 | запись (до) | 19.0 | 50.0 | 48762.0 | 31.8 | 28.3 | 39.9 | 0.0 | 48.5 | 6.8 | 0.0 | 0.0 | 14.5 | 0.0 | 5.0 | 4.0 | 0/1 |
| E2 | replay 0.35 | 17.0 | 47.0 | 48934.0 | 35.0 | 34.7 | 30.3 | 0.0 | 41.4 | 8.2 | 6.6 | 0.0 | 12.8 | 0.0 | 6.0 | 4.0 | 0/1 |
| E2 | replay 0.55 | 17.0 | 47.0 | 48641.0 | 35.2 | 32.6 | 32.1 | 0.0 | 41.6 | 8.2 | 6.6 | 0.0 | 14.6 | 0.0 | 6.0 | 4.0 | 0/1 |
| E2 | replay 0.70 | 18.0 | 44.0 | 44868.0 | 28.9 | 30.4 | 40.8 | 0.0 | 46.1 | 8.9 | 7.2 | 0.0 | 14.0 | 0.0 | 2.0 | 4.0 | 0/1 |
| E3 | запись (до) | 18.0 | 48.0 | 48060.0 | 35.7 | 0.0 | 64.3 | 0.0 | 42.5 | 0.0 | 0.0 | 0.0 | 36.0 | 0.0 | 0.0 | 4.0 | 0/1 |
| E3 | replay 0.35 | 19.0 | 48.0 | 48402.0 | 25.1 | 0.0 | 74.9 | 0.0 | 23.2 | 0.0 | 0.0 | 0.0 | 38.6 | 0.0 | 3.0 | 4.0 | 0/1 |
| E3 | replay 0.55 | 21.0 | 48.0 | 48748.0 | 24.9 | 0.0 | 75.1 | 0.0 | 23.1 | 0.0 | 0.0 | 0.0 | 40.9 | 0.0 | 2.0 | 4.0 | 0/1 |
| E3 | replay 0.70 | 14.0 | 29.0 | 29603.0 | 0.0 | 0.0 | 100.0 | 0.0 | 9.2 | 0.0 | 0.0 | 0.0 | 48.4 | 0.0 | 4.0 | 4.0 | 0/1 |
| E4 | запись (до) | 18.0 | 49.0 | 48473.0 | 2.7 | 8.9 | 88.3 | 0.0 | 0.0 | 8.9 | 0.0 | 34.0 | 21.7 | 0.0 | 6.0 | 4.0 | 0/1 |
| E4 | replay 0.35 | 18.0 | 47.0 | 46315.0 | 2.0 | 0.0 | 98.0 | 0.0 | 0.0 | 0.0 | 0.0 | 40.3 | 39.2 | 0.0 | 6.0 | 4.0 | 0/1 |
| E4 | replay 0.55 | 15.0 | 43.0 | 44756.0 | 1.6 | 0.0 | 98.4 | 0.0 | 0.0 | 0.0 | 0.0 | 40.1 | 40.6 | 0.0 | 6.0 | 4.0 | 0/1 |
| E4 | replay 0.70 | 12.0 | 17.0 | 17948.0 | 4.1 | 0.0 | 95.9 | 0.0 | 0.0 | 0.0 | 0.0 | 35.4 | 38.1 | 0.0 | 1.0 | 3.0 | 0/1 |
| E5 | запись (до) | 41.0 | 233.0 | 224225.0 | 16.3 | 24.9 | 58.8 | 0.0 | 43.9 | 9.0 | 8.7 | 3.6 | 13.5 | 0.0 | 11.0 | 4.0 | 0/6 |
| E5 | replay 0.35 | 38.0 | 230.0 | 231497.0 | 20.0 | 26.1 | 53.9 | 0.0 | 44.6 | 8.9 | 10.6 | 3.2 | 12.0 | 0.0 | 18.0 | 4.0 | 0/6 |
| E5 | replay 0.55 | 38.0 | 230.0 | 231497.0 | 20.0 | 26.1 | 53.9 | 0.0 | 44.6 | 8.9 | 10.6 | 3.2 | 12.0 | 0.0 | 18.0 | 4.0 | 0/6 |
| E5 | replay 0.70 | 36.0 | 176.0 | 176175.0 | 22.1 | 23.5 | 54.4 | 0.0 | 52.4 | 6.2 | 12.7 | 4.2 | 12.5 | 0.0 | 8.0 | 4.0 | 0/6 |
| E6 | запись (до) | 20.0 | 48.0 | 48344.0 | 52.8 | 6.4 | 40.8 | 0.0 | 50.5 | 6.4 | 0.0 | 0.0 | 20.1 | 0.0 | 2.0 | 4.0 | 0/1 |
| E6 | replay 0.35 | 21.0 | 47.0 | 48288.0 | 44.4 | 6.5 | 49.0 | 0.0 | 37.4 | 6.5 | 0.0 | 0.0 | 31.6 | 0.0 | 4.0 | 4.0 | 0/1 |
| E6 | replay 0.55 | 21.0 | 47.0 | 48288.0 | 44.4 | 6.5 | 49.0 | 0.0 | 37.4 | 6.5 | 0.0 | 0.0 | 31.6 | 0.0 | 4.0 | 4.0 | 0/1 |
| E6 | replay 0.70 | 21.0 | 47.0 | 45333.0 | 17.3 | 2.4 | 80.3 | 0.0 | 17.3 | 2.4 | 0.0 | 0.0 | 53.6 | 0.0 | 2.0 | 4.0 | 0/1 |

Размер контекста по символам: E1 43 206 (запись) → 36 772 / 36 772 / **7 616** при 0,35 / 0,55 / 0,70; E2 48 762 → 48 934 / 48 641 / 44 868; E3 48 060 → 48 402 / 48 748 / **29 603**; E4 48 473 → 46 315 / 44 756 / **17 948**; E5 224 225 → 231 497 / 231 497 / 176 175; E6 48 344 → 48 288 / 48 288 / 45 333. При 0,70 контекст E1 и E4 съёживается в 3–6 раз.

### Запись (до) → воспроизведение 0,70 (после): по прогонам

| тема | запись | replay | набор | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | 22stxiz7 | nbjtec5l | до | 18 | 40 | 43206 | 30.9 | 5.4 | 63.7 | 0 | 42.5 | 5.4 | 35.2 | 0.0 | 9.9 | 0 | 7 | 4 | 0/1 |
| E1 | 22stxiz7 | nbjtec5l | после | 6 | 6 | 7616 | 0.0 | 0.0 | 100.0 | 0 | 0.0 | 0.0 | 100.0 | 0.0 | 0.0 | 0 | 0 | 1 | 0/1 |
| E2 | z3x5q3s6 | urzexnau | до | 19 | 50 | 48762 | 31.8 | 28.3 | 39.9 | 0 | 48.5 | 6.8 | 0.0 | 0.0 | 14.5 | 0 | 5 | 4 | 0/1 |
| E2 | z3x5q3s6 | urzexnau | после | 18 | 44 | 44868 | 28.9 | 30.4 | 40.8 | 0 | 46.1 | 8.9 | 7.2 | 0.0 | 14.0 | 0 | 2 | 4 | 0/1 |
| E3 | zno4ycg4 | ng4imdsb | до | 18 | 48 | 48060 | 35.7 | 0.0 | 64.3 | 0 | 42.5 | 0.0 | 0.0 | 0.0 | 36.0 | 0 | 0 | 4 | 0/1 |
| E3 | zno4ycg4 | ng4imdsb | после | 14 | 29 | 29603 | 0.0 | 0.0 | 100.0 | 0 | 9.2 | 0.0 | 0.0 | 0.0 | 48.4 | 0 | 4 | 4 | 0/1 |
| E4 | 3owymbpk | azgtbnf2 | до | 18 | 49 | 48473 | 2.7 | 8.9 | 88.3 | 0 | 0.0 | 8.9 | 0.0 | 34.0 | 21.7 | 0 | 6 | 4 | 0/1 |
| E4 | 3owymbpk | azgtbnf2 | после | 12 | 17 | 17948 | 4.1 | 0.0 | 95.9 | 0 | 0.0 | 0.0 | 0.0 | 35.4 | 38.1 | 0 | 1 | 3 | 0/1 |
| E5 | x65ytglz | izlcvqqk | до | 41 | 233 | 224225 | 16.3 | 24.9 | 58.8 | 0 | 43.9 | 9.0 | 8.7 | 3.6 | 13.5 | 0 | 11 | 4 | 0/6 |
| E5 | x65ytglz | izlcvqqk | после | 36 | 176 | 176175 | 22.1 | 23.5 | 54.4 | 0 | 52.4 | 6.2 | 12.7 | 4.2 | 12.5 | 0 | 8 | 4 | 0/6 |
| E6 | iwgbyxla | zoc2zzyq | до | 20 | 48 | 48344 | 52.8 | 6.4 | 40.8 | 0 | 50.5 | 6.4 | 0.0 | 0.0 | 20.1 | 0 | 2 | 4 | 0/1 |
| E6 | iwgbyxla | zoc2zzyq | после | 21 | 47 | 45333 | 17.3 | 2.4 | 80.3 | 0 | 17.3 | 2.4 | 0.0 | 0.0 | 53.6 | 0 | 2 | 4 | 0/1 |

Совпадение URL запись / воспроизведение 0,70:

```
E1: URL в контексте запись 18 / replay 6, общих 6, только в записи 12, только в replay 0; source_map 18 / 6
E2: URL в контексте запись 19 / replay 18, общих 14, только в записи 5, только в replay 4; source_map 19 / 18
E3: URL в контексте запись 18 / replay 14, общих 7, только в записи 11, только в replay 7; source_map 18 / 14
E4: URL в контексте запись 18 / replay 12, общих 10, только в записи 8, только в replay 2; source_map 18 / 12
E5: URL в контексте запись 41 / replay 36, общих 36, только в записи 5, только в replay 0; source_map 41 / 36
E6: URL в контексте запись 20 / replay 21, общих 12, только в записи 8, только в replay 9; source_map 20 / 21
```

Фильтр мусора и остальные отсечения в воспроизведении 0,70 (`context_stats`, сумма по контекстам прогона):

| тема | replay | чанков до фильтра | отброшено мусор | по правилам | старые версии | лимит на URL | дубли абзацев | бюджет |
|---|---|---|---|---|---|---|---|---|
| E1 | nbjtec5l | 11 | 3 | {'page_stub': 3} | 1 | 0 | 15 | 0 |
| E2 | urzexnau | 52 | 1 | {'page_stub': 1} | 1 | 5 | 13 | 0 |
| E3 | ng4imdsb | 31 | 2 | {'numbered_listing': 2} | 0 | 0 | 0 | 0 |
| E4 | azgtbnf2 | 19 | 1 | {'numbered_listing': 1} | 0 | 0 | 4 | 0 |
| E5 | izlcvqqk | 206 | 2 | {'page_stub': 2} | 1 | 26 | 81 | 0 |
| E6 | zoc2zzyq | 63 | 2 | {'page_stub': 2} | 7 | 7 | 12 | 0 |

#### Карточка: запись (до) и воспроизведения 0,35 / 0,55 / 0,70 (по одному прогону на тему)

| тема | набор | duration_s | plan_s | collect_s | write_s | max_prompt_tokens | chars | has_conclusion | sources_sections | truncated | marks | must_mention | nc_patterns | off_topic | cited_n | invalid_n |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | replay 0.35 (1) | 56 | 0.0 | 12.5 | 42.8 | 11496 | 7987 | 1/1 | 1 | 0/1 | 3 | 66.7 | 0 | 0 | 11 | 0 |
| E1 | replay 0.55 (1) | 54 | 0.0 | 11.6 | 42.6 | 11496 | 7624 | 1/1 | 1 | 0/1 | 5 | 66.7 | 0 | 0 | 10 | 0 |
| E1 | replay 0.70 (1) | 38 | 0.0 | 13.2 | 25.5 | 3506 | 5179 | 1/1 | 1 | 0/1 | 2 | 33.3 | 0 | 0 | 6 | 0 |
| E2 | replay 0.35 (1) | 56 | 0.0 | 5.5 | 51.1 | 14223 | 10123 | 1/1 | 1 | 0/1 | 0 | 33.3 | 0 | 0 | 15 | 0 |
| E2 | replay 0.55 (1) | 54 | 0.0 | 5.1 | 48.7 | 14034 | 9453 | 1/1 | 1 | 0/1 | 3 | 26.7 | 0 | 0 | 15 | 0 |
| E2 | replay 0.70 (1) | 55 | 0.0 | 5.1 | 50.5 | 13083 | 10493 | 1/1 | 1 | 0/1 | 4 | 26.7 | 0 | 0 | 17 | 0 |
| E3 | replay 0.35 (1) | 51 | 0.0 | 8.4 | 42.4 | 12542 | 9074 | 1/1 | 1 | 0/1 | 5 | 60.0 | 0 | 0 | 13 | 0 |
| E3 | replay 0.55 (1) | 49 | 0.0 | 8.0 | 40.7 | 12543 | 8981 | 1/1 | 1 | 0/1 | 2 | 40.0 | 1 | 0 | 13 | 0 |
| E3 | replay 0.70 (1) | 42 | 0.0 | 8.2 | 33.9 | 7550 | 7986 | 1/1 | 1 | 0/1 | 2 | 60.0 | 0 | 0 | 13 | 0 |
| E4 | replay 0.35 (1) | 50 | 0.0 | 6.0 | 44.5 | 14116 | 8673 | 1/1 | 1 | 0/1 | 11 | 59.1 | 1 | 0 | 15 | 0 |
| E4 | replay 0.55 (1) | 50 | 0.0 | 6.2 | 43.8 | 13579 | 8485 | 1/1 | 1 | 0/1 | 10 | 63.6 | 1 | 0 | 12 | 0 |
| E4 | replay 0.70 (1) | 34 | 0.0 | 5.9 | 28.0 | 6013 | 6480 | 0/1 | 1 | 0/1 | 9 | 18.2 | 0 | 0 | 10 | 0 |
| E5 | replay 0.35 (1) | 324 | 0.0 | 3.1 | 320.9 | 18392 | 35414 | 1/1 | 1 | 0/1 | 2 | 53.3 | 2 | 0 | 27 | 0 |
| E5 | replay 0.55 (1) | 314 | 0.0 | 3.2 | 310.8 | 18392 | 33874 | 1/1 | 1 | 0/1 | 0 | 53.3 | 2 | 0 | 28 | 0 |
| E5 | replay 0.70 (1) | 265 | 0.0 | 3.2 | 261.8 | 13044 | 33773 | 1/1 | 1 | 0/1 | 1 | 40.0 | 1 | 0 | 28 | 0 |
| E6 | replay 0.35 (1) | 50 | 0.0 | 5.9 | 44.2 | 13691 | 9005 | 1/1 | 1 | 0/1 | 1 | 50.0 | 0 | 0 | 17 | 0 |
| E6 | replay 0.55 (1) | 53 | 0.0 | 6.2 | 47.2 | 13691 | 9277 | 1/1 | 1 | 0/1 | 0 | 41.7 | 0 | 0 | 18 | 0 |
| E6 | replay 0.70 (1) | 52 | 0.0 | 5.8 | 46.5 | 11925 | 9658 | 1/1 | 1 | 0/1 | 2 | 33.3 | 0 | 0 | 19 | 0 |

`plan_s` = 0 в воспроизведении: подзапросы не планируются (берутся из записи). Среднее по всем темам:

| набор | прогонов | must_mention, % (среднее по прогонам) | пометки валидатора (среднее) | must_not_claim (сумма) | off_topic (сумма) |
|---|---|---|---|---|---|
| база | 13 | 60.7 | 3.4 | 3 | 0 |
| фаза 1 | 12 | 61.0 | 3.5 | 2 | 0 |
| фаза 2 (4) | 4 | 59.4 | 3 | 1 | 0 |
| запись (до) | 6 | 55.1 | 2.3 | 1 | 0 |
| replay 0.35 | 6 | 53.7 | 3.7 | 3 | 0 |
| replay 0.55 | 6 | 48.7 | 3.3 | 4 | 0 |
| replay 0.70 | 6 | 35.2 | 3.3 | 1 | 0 |

### Что получилось и открытые вопросы
- Записи и воспроизведение работают; дальнейшие правки проверяются воспроизведением без Tavily (стоимость — только LLM и Ollama: 6 воспроизведений ≈ 8 мин).
- Правила фильтра убирают 13 из 37 «мусор» при потере 2 из 65 «по теме»; цель «≥ половины» без порога сходства не достигнута.
- Порог 0,70 резко сокращает контекст E1, E3, E4 и снижает `must_mention` (среднее по шести прогонам 55,1 → 35,2; при 0,55 — 48,7; при 0,35 — 53,7); решение по порогу — за ревьюером. Развёрнутая версия сейчас: ядро `0.3.18`, бот `0.6.15`, порог 0,70, `SEARCH_CACHE=off`.



## 13. Ревью фазы 3 (ревьюер)

Воспроизведение детерминировано (`py2dykfv` → `rowkk25p`, `fjctgnit`: `source_map`, контекст и `context_stats` совпадают),
Tavily в replay 0 по `search_stats`. Найденная агентом ошибка PDF-скрапера ядра (`str(doc)` вместо трёх значений — ни один
PDF не скрапился с волны 0) — главная находка фазы. Фильтр мусора: 13 из 37 при потере 2 из 65 — цель «≥ половины» не
достигнута, но правила точные; остаток мусора — текст соседних тем, правилами его не отличить.

- **R-3.1** Порог 0,70 не принимается: при нём из контекста E1 и E3 уходят все primary (30,9 → 0 %, 35,7 → 0 %),
  контекст E1 сжимается в 6 раз, E4 теряет вывод, `must_mention` 53,7 → 35,2 при том же коде. Лист MP-22 уже показал, что
  порог мусор не отделяет (0,70: 29 из 37 мусора остаётся). `SIMILARITY_THRESHOLD` = 0,35 в `values.yaml`; MP-22 закрыт
  результатом «порог не помогает», порог по подзапросу/профилю — backlog (строка агента).
- **R-3.2** Отметки «запись (до)» сравнивают живой поиск с `0.3.17` и replay с `0.3.18`: разница E1 43 206 → 36 772 при
  0,35 — это новый скрапер (MP-15), а не порог. В итог волны идут только сравнения база → живая приёмка.
- **R-3.3** `SEARCH_CACHE=off` в развёрнутой версии обязателен; записи `outputs/search_cache/` — не удалять до конца
  волны (нужны для перепроверок без Tavily). Восемь испорченных `runs` оставлены с пометкой — так и оставить.
| 2026-10-17 | рабочий агент | **Фаза 5 (живая приёмка)**: R-3.1 (порог 0,35, revision 50), 11 живых прогонов E1–E4, E6 × 2 и E5 × 1 при `SEARCH_CACHE=off` (189 запросов Tavily, без ошибок). К1: primary выше базы на E2, E3, E5, E6, ниже на E1 (42,2 → 17,5), stale и deny 0; К2: 10/10/10 только на E2; К3: ниже базы E1, E4, E5, среднее 60,7 → 58,0; К4: E4 1,76× (PDF st.com, таймаут 60 с); К5: тесты есть. Не чинил — «Фаза 5: результаты» (§14). |

## 14. Фаза 5: результаты (живая приёмка)

Ядро `0.3.18`, бот `0.6.15`, helm revision **50** (`SIMILARITY_THRESHOLD` 0,35 — R-3.1, `SEARCH_CACHE=off` — R-3.3, `MAX_ITERATIONS` 6, `MAX_CHUNKS_PER_SOURCE` 4; поды Ready; код и образы не менялись). Записи `outputs/search_cache/` не удалял; восемь испорченных `runs` фазы 2 — как были. Прогоны — строго по одному (`running = 0` перед каждым), 11 штук, 23:38–00:03, через `scripts/run_in_bot_pod.sh`. База — конец волны 1 (как в §4 / PW-0.4): E1–E4, E6 × 2 фазы 5 волны 1 и E5 × 3 (R-5.1). Выводов о качестве отчётов не делаю — слепая сверка у ревьюера.

**Tavily:** 189 запросов по `search_stats.tavily_requests` (12, 12, 14, 16, 47, 16 | 12, 12, 14, 17, 17), ошибок поиска нет, `/usage` остался 63 из 1000 (счётчик не обновляется — см. backlog).

### run_id для слепой сверки

| тема | приёмка k1 | приёмка k2 | база (PW-0.4) |
|---|---|---|---|
| E1 | `i6ew4uw2` | `cwpfsnlr` | `h7az3u6r`, `zxnso2zv` |
| E2 | `ob2v5ec5` | `cxwd3qkx` | `2shfts2m`, `erinejiw` |
| E3 | `ogdy4xty` | `clarctyy` | `2k6s344w`, `gvnmiz4a` |
| E4 | `lvbqlsyf` | `apixvkxc` | `ezvqh5zl`, `kalaf62y` |
| E5 (detailed) | `fhc5k356` | — | `jlljm3qk`, `pkt5h43y`, `76liovmx` |
| E6 | `7hs652vk` | `mrkdauzm` | `qmo4m4u7`, `oggkskwq` |

Пути: `outputs/<дата>/<ЧЧ-ММ>_<тема>_<run_id>/report.md` и `trace.json` рядом; приёмка — `outputs/2026-10-16/23-3x…00-0x` и далее (по `run_id`; полные имена в `outputs/`), база — `outputs/2026-10-16/15-5x…16-14` (фаза 5 волны 1) и R-5.1 (`17-42`, `17-51`, `18-01`).

### К1. Доля первоисточников, устаревшие версии, deny

| тема | база: primary % (прогоны) | среднее | приёмка: primary % (прогоны) | среднее | stale chunks (база → приёмка) | deny chunks (база → приёмка) |
|---|---|---|---|---|---|---|
| E1 | [50.7, 33.6] | 42.2 | [10.7, 24.4] | **17.5** | 24 → 0 | 12 → 0 |
| E2 | [29.8, 14.9] | 22.4 | [41.8, 41.0] | 41.4 | 0 → 0 | 2 → 0 |
| E3 | [0.0, 0.0] | 0.0 | [35.2, 26.2] | 30.7 | 0 → 0 | 0 → 0 |
| E4 | [0.0, 0.0] | 0.0 | [2.1, 1.5] | 1.8 | 0 → 0 | 4 → 0 |
| E5 | [15.1, 16.1, 16.0] | 15.7 | [17.9] | 17.9 | 0 → 0 | 25 → 0 |
| E6 | [12.6, 6.0] | 9.3 | [74.8, 54.9] | 64.8 | 3 → 0 | 5 → 0 |

**Критерий 1 не выполнен на E1:** `primary_share` 42,2 → 17,5 (оба прогона ниже базы: 10,7 и 24,4 против 50,7 и 33,6). В `context_stats` обоих прогонов E1 правило `doxygen_reference` отбросило по 2 чанка (+ `page_stub` 1–2) — вероятная причина (страницы справочника `doc.dpdk.org/api/…` — primary); по URL не проверял. На E4 рост символический (0 → 1,8 %): `www.st.com` недоступен, PDF не скачиваются (см. К4). На остальных темах выше базы; устаревших версий и deny-чанков нет (24 → 0 на E1, 3 → 0 на E6; deny 48 → 0 по всем).

### К2. Первые 10 источников `source_map` в паре k1 / k2 (E1–E4, E6)

| тема | набор | общих из 10 (множество) | совпадение порядка с начала | позиций совпало |
|---|---|---|---|---|
| E1 | база | 6 | 0 | 0 |
| E1 | приёмка | 6 | 1 | 1 |
| E2 | база | 6 | 0 | 1 |
| E2 | приёмка | **10** | **10** | **10** |
| E3 | база | 1 | 0 | 0 |
| E3 | приёмка | 8 | 0 | 0 |
| E4 | база | 5 | 1 | 3 |
| E4 | приёмка | 9 | 0 | 0 |
| E6 | база | 8 | 4 | 8 |
| E6 | приёмка | 7 | 1 | 3 |

**Критерий 2 («одинаковые первые 10 источников в двух прогонах») полностью выполнен только на E2**. По множеству: E1 6, E3 8, E4 9, E6 7 из 10 (база 6, 1, 5, 8). По порядку — 0–1 с начала везде, кроме E2: номера `[n]` присваиваются в порядке появления в контексте, а он зависит от того, какие URL пришли в этом прогоне (живой поиск Tavily и подзапросы модели различаются между прогонами; воспроизведение одной записи дало идентичные списки — `py2dykfv` / `rowkk25p` / `fjctgnit`).

### К3. Золотой счёт и пометки валидатора

| тема | must_mention, %: база | приёмка (среднее пары) | пометки валидатора: база → приёмка |
|---|---|---|---|
| E1 | 91.7 | 62.5 | 1.5 → 3 |
| E2 | 33.3 | 43.4 | 1 → 0.5 |
| E3 | 53.3 | 60.0 | 2 → 4.5 |
| E4 | 84.1 | 68.2 | 12.5 → 2 |
| E5 | 57.8 | 53.3 | 2 → 3 |
| E6 | 45.8 | 58.4 | 2 → 3.5 |
| **все темы** | **60.7** | **58.0** | 3.4 → 2.7 |

Средние по теме при 1–2 прогонах — шум (решение о значимости у ревьюера). **Критерий 3 по буквальному тексту («не ниже базы ни на одной теме») не выполнен:** ниже базы E1 (91,7 → 62,5), E4 (84,1 → 68,2), E5 (57,8 → 53,3); среднее по всем темам 60,7 → 58,0. Пометки валидатора в среднем 3,4 → 2,7; выросли на E1, E3, E5, E6, упали на E4 (12,5 → 2) и E2. `must_not_claim`: приёмка — 3 срабатывания паттернов на 11 прогонов (E2 k1 2, E5 1), база — 3 на 13; `off_topic` 0 везде; `cited_n` / `invalid_n`: `invalid_n` 0 в 11 из 11.

### К4. Длительность

| тема | база, с | приёмка, с | отношение | предел 1,3× |
|---|---|---|---|---|
| E1 | 62.5 | 59 | 0.94 | ок (≤ 81) |
| E2 | 59.5 | 67.5 | 1.13 | ок |
| E3 | 58.5 | 59 | 1.01 | ок |
| E4 | 67 | **118** | **1.76** | **нет** (≤ 81) |
| E5 | 527 | 405 | 0.77 | ок (≤ 688) |
| E6 | 62 | 77.5 | 1.25 | ок (граница) |

**Критерий 4 не выполнен на E4** (118 и 120 с против ≤ 81). Причина по цифрам: стадия «сбор» 64–68 с против 11–16 с в базе; в обоих прогонах в исследование попал PDF `www.st.com/content/ccc/resource/training/…/STM32H7-Peripheral-Serial_Peripheral_interface_SPI.pdf`, который `www.st.com` не отдаёт (соединение принимает, ответа нет). Патч 20c (PDF-скрапер, фаза 3) поставил таймаут чтения 60 с вместо прежних 5 с — скачивание ждёт 60 с (`Download timed out` в логе ядра в обоих прогонах). E6 на границе (1,25): сбор 21 с против 6 с в базе (аспекты и проход primary).

### К5. Тесты (файл::тест, в контейнере `make test`: 885 passed / 4 skipped)

- **Версия, тип, ярус, `doc_key`:** `test_source_meta.py::test_tier_type_version_on_real_urls` (40 реальных URL), `::test_lwn_rfc_is_a_mailing_list_by_title_or_body_text_only`, `::test_version_title_fallbacks_and_url_wins`, `::test_version_order_and_old_marker`, `::test_doc_key_is_the_same_for_all_versions_of_a_document`, `::test_doc_key_keeps_distinct_documents_apart`; `test_core_context.py::test_header_has_tier_type_and_optional_version`, `::test_mailing_list_header_says_it_is_a_proposal`, `::test_only_the_newest_version_of_a_document_stays_and_the_rest_is_listed`, `::test_equal_versions_and_unrelated_documents_are_kept`, `::test_an_explicit_old_marker_is_always_dropped_with_a_null_kept_url`, `::test_readthedocs_dpdk_is_the_same_document_as_the_dpdk_guides`, `::test_source_type_is_decided_once_per_run_and_is_the_same_in_every_context`, `::test_lwn_type_is_decided_once_per_url_from_all_its_chunks`; сверка копии `source_meta`: `::test_core_copy_of_source_meta_is_the_bot_module_verbatim`.
- **Порядок, лимит на URL, дедуп, бюджет целыми чанками:** `test_core_context.py::test_order_is_tier_then_newer_version_then_url_and_never_random`, `::test_at_most_k_chunks_per_url_in_page_order`, `::test_budget_takes_whole_chunks_and_never_cuts_one`, `::test_a_single_chunk_larger_than_the_budget_is_still_sent_whole`, `::test_identical_chunks_once_and_repeated_paragraphs_cut_from_the_second_copy`, `::test_chunk_left_without_content_after_dedup_is_dropped`, `::test_numbers_are_run_wide_and_chunks_of_a_url_share_one_header`, `::test_leading_space_headers_of_later_subqueries_are_chunks_too`.
- **Разбор аспектов, pinned:** `test_topic_aspects.py::test_aspects_of_the_experiment_topics`, `::test_a_topic_without_a_colon_has_no_aspects`, `::test_aspects_are_capped_at_four_and_split_only_the_last_item_on_and`, `::test_pinned_for_hardware_is_short`, `::test_payload_carries_aspects_for_all_profiles_and_a_single_pinned_for_hardware`.
- **Фильтр, скрапер, поиск, кэш:** `test_mp15.py` (правила, страница с заголовками, PDF, патчи 20), `test_core_search.py` (два прохода, deny до скрапинга, R-2.1, `no_sources`), `test_search_cache.py`.

### context_metrics по темам: база → приёмка (среднее)

| тема | набор | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | база | 12.5 | 47.0 | 49016.5 | 42.2 | 9.8 | 36.9 | 6.0 | 61.2 | 0.9 | 9.1 | 0.0 | 0.0 | 12.0 | 65.0 | 9.5 | 2/2 |
| E1 | приёмка | 11.0 | 28.5 | 30547.0 | 17.5 | 8.8 | 73.7 | 0.0 | 30.8 | 0.0 | 25.6 | 0.0 | 14.4 | 0.0 | 4.5 | 4.0 | 0/2 |
| E2 | база | 16.0 | 47.0 | 49017.0 | 22.4 | 15.1 | 60.5 | 1.0 | 52.1 | 0.0 | 7.4 | 0.0 | 14.1 | 0.0 | 13.0 | 6.0 | 2/2 |
| E2 | приёмка | 17.5 | 47.0 | 48130.5 | 41.4 | 31.6 | 27.0 | 0.0 | 43.6 | 8.6 | 8.9 | 3.9 | 11.2 | 0.0 | 5.5 | 4.0 | 0/2 |
| E3 | база | 16.5 | 47.5 | 49015.0 | 0.0 | 6.4 | 93.6 | 0.0 | 0.0 | 6.4 | 0.0 | 6.8 | 48.3 | 0.0 | 17.0 | 8.0 | 2/2 |
| E3 | приёмка | 19.0 | 47.5 | 48368.5 | 30.7 | 0.0 | 69.3 | 0.0 | 30.7 | 0.0 | 0.0 | 4.5 | 50.6 | 0.0 | 1.5 | 4.0 | 0/2 |
| E4 | база | 13.0 | 47.5 | 49016.5 | 0.0 | 5.8 | 91.8 | 2.0 | 0.5 | 26.9 | 0.0 | 3.5 | 39.0 | 0.0 | 15.0 | 10.0 | 2/2 |
| E4 | приёмка | 17.0 | 44.0 | 46188.0 | 1.8 | 0.0 | 98.2 | 0.0 | 0.0 | 0.0 | 0.0 | 20.4 | 43.4 | 0.0 | 4.5 | 4.0 | 0/2 |
| E5 | база | 38.3 | 245.7 | 251943.7 | 15.7 | 24.6 | 56.9 | 8.3 | 43.9 | 6.0 | 5.9 | 0.7 | 17.3 | 0.0 | 82.3 | 9.7 | 3/18 |
| E5 | приёмка | 48.0 | 256.0 | 260076.0 | 17.9 | 26.1 | 56.0 | 0.0 | 46.4 | 3.3 | 8.2 | 0.0 | 14.0 | 0.0 | 28.0 | 4.0 | 0/6 |
| E6 | база | 16.5 | 45.0 | 49023.0 | 9.3 | 11.2 | 72.7 | 2.5 | 11.4 | 11.2 | 0.0 | 0.0 | 51.5 | 1.5 | 17.5 | 8.0 | 2/2 |
| E6 | приёмка | 19.5 | 48.5 | 47794.0 | 64.8 | 8.6 | 26.5 | 0.0 | 29.2 | 8.6 | 0.0 | 0.0 | 11.4 | 0.0 | 6.5 | 4.0 | 0/2 |

### Карточка по прогонам приёмки

| run | тема | время, с | сбор, с | max prompt | Conclusion | пометки | must_mention % | must_not_claim | cited_n/invalid_n | URL в контексте | junk (по правилам) | tavily запросов | ошибки поиска |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| i6ew4uw2 | E1 k1 | 62 | 10.9 | 8922 | да | 4 | 58.3 | 0 | 7/0 | 10 | {'doxygen_reference': 2, 'page_stub': 1} | 12 | {} |
| ob2v5ec5 | E2 k1 | 68 | 7.5 | 14361 | да | 1 | 46.7 | 2 | 14/0 | 17 | {'page_stub': 1} | 12 | {} |
| ogdy4xty | E3 k1 | 58 | 9.7 | 12969 | да | 5 | 46.7 | 0 | 13/0 | 19 | {'page_stub': 1, 'fragmented_text': 2, 'numbered_listing': 1} | 14 | {} |
| lvbqlsyf | E4 k1 | 118 | 67.6 | 13496 | да | 3 | 54.5 | 0 | 12/0 | 18 | {'numbered_listing': 1, 'page_chrome': 2} | 16 | {} |
| fhc5k356 | E5 k1 | 405 | 33.1 | 25039 | да | 3 | 53.3 | 1 | 35/0 | 49 | {'page_stub': 1} | 47 | {} |
| 7hs652vk | E6 k1 | 80 | 21.0 | 15243 | да | 4 | 50.0 | 0 | 12/0 | 20 | {'fragmented_text': 3} | 16 | {} |
| cwpfsnlr | E1 k2 | 56 | 9.8 | 10796 | да | 2 | 66.7 | 0 | 10/0 | 12 | {'doxygen_reference': 2, 'page_stub': 2} | 12 | {} |
| cxwd3qkx | E2 k2 | 67 | 10.8 | 13906 | да | 0 | 40.0 | 0 | 15/0 | 18 | {'page_stub': 1, 'link_list': 1} | 12 | {} |
| clarctyy | E3 k2 | 60 | 7.3 | 12360 | да | 4 | 73.3 | 0 | 15/0 | 19 | {'fragmented_text': 2, 'numbered_listing': 1} | 14 | {} |
| apixvkxc | E4 k2 | 118 | 64.4 | 14593 | да | 1 | 81.8 | 0 | 9/0 | 16 | {'numbered_listing': 2, 'page_chrome': 2} | 17 | {} |
| mrkdauzm | E6 k2 | 75 | 20.7 | 14702 | да | 3 | 66.7 | 0 | 13/0 | 19 | {'fragmented_text': 1, 'page_stub': 3} | 17 | {} |

Всего запросов Tavily по search_stats: 189

### Карточка по темам: база → приёмка (среднее)

| тема | набор | duration_s | plan_s | collect_s | write_s | max_prompt_tokens | chars | has_conclusion | sources_sections | truncated | marks | must_mention | nc_patterns | off_topic | cited_n | invalid_n |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | база (2) | 62.5 | 6.9 | 9.2 | 46.6 | 14168 | 8804 | 2/2 | 1 | 0/2 | 1.5 | 91.7 | 0 | 0 | 7.5 | 0 |
| E1 | приёмка (2) | 59 | 11.2 | 10.4 | 37.6 | 9859 | 7839 | 2/2 | 1 | 0/2 | 3 | 62.5 | 0 | 0 | 8.5 | 0 |
| E2 | база (2) | 59.5 | 9.5 | 6.7 | 43.4 | 13741.5 | 8196 | 2/2 | 1 | 0/2 | 1 | 33.3 | 0 | 0 | 14 | 0 |
| E2 | приёмка (2) | 67.5 | 7.7 | 9.1 | 51.1 | 14133.5 | 9725 | 2/2 | 1 | 0/2 | 0.5 | 43.4 | 1 | 0 | 14.5 | 0 |
| E3 | база (2) | 58.5 | 6.9 | 7.2 | 44.6 | 12133 | 9321 | 2/2 | 1 | 0/2 | 2 | 53.3 | 0 | 0 | 16 | 0 |
| E3 | приёмка (2) | 59 | 6.8 | 8.5 | 43.2 | 12664.5 | 9018.5 | 2/2 | 1 | 0/2 | 4.5 | 60.0 | 0 | 0 | 14 | 0 |
| E4 | база (2) | 67 | 6.7 | 15.8 | 44.7 | 16308 | 7252.5 | 2/2 | 1 | 0/2 | 12.5 | 84.1 | 0 | 0 | 9 | 0 |
| E4 | приёмка (2) | 118 | 7.2 | 66.0 | 45.1 | 14044.5 | 8608.5 | 2/2 | 1 | 0/2 | 2 | 68.2 | 0 | 0 | 10.5 | 0 |
| E5 | база (3) | 527 | 7.9 | 40.2 | 478.7 | 14799 | 35835.3 | 3/3 | 1 | 0/3 | 2 | 57.8 | 1 | 0 | 26 | 0 |
| E5 | приёмка (1) | 405 | 3.2 | 33.1 | 368.3 | 25039 | 35886 | 1/1 | 1 | 0/1 | 3 | 53.3 | 1 | 0 | 35 | 0 |
| E6 | база (2) | 62 | 6.9 | 5.9 | 49.3 | 14091 | 9558.5 | 2/2 | 1 | 0/2 | 2 | 45.8 | 0 | 0 | 12.5 | 0 |
| E6 | приёмка (2) | 77.5 | 7.7 | 20.8 | 49.2 | 14972.5 | 10000.5 | 2/2 | 1 | 0/2 | 3.5 | 58.4 | 0 | 0 | 12.5 | 0 |

### Итог по критериям (без оценки качества отчётов)
К1 — не выполнен на E1 (primary 42,2 → 17,5; причина: правило `doxygen_reference` + состав выдачи), на остальных темах выше базы, stale и deny 0; К2 — только E2 (10/10/10), на остальных по множеству 6–9 из 10, порядок 0–1; К3 — ниже базы E1, E4, E5, среднее 60,7 → 58,0, пометки 3,4 → 2,7; К4 — E4 1,76× (PDF `st.com`, таймаут 60 с), остальные в пределе; К5 — тесты есть. Чинить не пытался.
| 2026-10-17 | рабочий агент | **R-5.1, R-5.2** (после приёмки): PDF-скачивание — connect 5 / read 15 / всего 25 с (`PDF_TIMEOUT_S`), E4 сбор 64–68 → 17–21 с, прогон 118 → 77 с (1,15×); потеря primary на E1 — ошибка скрапера MP-15 (обёртки с `nav`/`sidebar` в имени класса удаляли страницу целиком, 12 из 88 страниц теряли > 50 % текста), исправлена; правила фильтра для primary не менялись; ядро `0.3.19`, revision 52; перепрогон E1 × 2, E4 × 2 (54 запроса): E1 primary 17,5 → 21,7 %, E4 77 с. «R-5: результаты» (§15). |

## 15. R-5: результаты

**К2 — решение ревьюера (запись):** порядок первых 10 источников на живой выдаче не воспроизводим; мера критерия 2 — совпадение множества первых 10 в паре k1 / k2: E2 10, E4 9, E3 8, E6 7, E1 6. К3 — оценка слепой сверкой ревьюера (база E1 91,7 — шум: в фазе 2 было 58,3; среднее 60,7 → 58,0 в пределах шума).

Ядро `0.3.19`, бот `0.6.15`, helm revision **51** (воспроизведение записи) и **52** (`SEARCH_CACHE=off`, `SIMILARITY_THRESHOLD` 0,35, `PDF_TIMEOUT_S` 25, `MAX_CHUNKS_PER_SOURCE` 4, `MAX_ITERATIONS` 6; поды Ready). Тесты 890 passed / 4 skipped, ruff и mypy чистые.

### R-5.1 (К4, E4): таймаут PDF
`download_pdf` (`researchlab_scrape.py`, патч 20c): connect 5 с, read 15 с за ожидание, общий предел на скачивание одного PDF `PDF_TIMEOUT_S` = 25 с (ConfigMap `pdfTimeoutS`, `values.yaml` — явно; предел проверяется на каждом куске, поэтому «капающий» хост тоже ограничен; connect и read не больше общего предела). Тесты: `test_mp15.py::test_pdf_download_total_limit_stops_a_trickling_host`, `::test_a_silent_host_is_bounded_by_the_read_timeout`. Результат на E4: сбор **64–68 с → 17,5 и 21,2 с**, прогон 118 → 72 и 82 с (среднее 77 с при пределе 81; база 67 с, 1,15×). В обоих прогонах PDF `www.st.com/content/ccc/…SPI.pdf` по-прежнему попал в выдачу и по-прежнему не скачивается — теперь за ≤ 25 с.

### R-5.2 (К1, E1): разбор — основная потеря в скраперe MP-15, не в правилах фильтра

Первоисточники (`primary`) в контексте базы E1 (`h7az3u6r`, `zxnso2zv`) и их судьба в приёмке (`i6ew4uw2`, `cwpfsnlr`); «скрапер» = `Content too short or empty` в логе ядра сразу после `Added source url to research`:

| primary-URL базы | где в базе (симв.) | приёмка `i6ew4uw2` | приёмка `cwpfsnlr` |
|---|---|---|---|
| `doc.dpdk.org/api/rte__ring_8h.html` | оба (3239, 2139) | в контексте (1022; два чанка отбросил `doxygen_reference`) | в контексте (1022) |
| `doc.dpdk.org/api/rte__ring__rts_8h.html` | `h7az3u6r` (4387) | не пришёл из поиска | в контексте (2416) |
| `doc.dpdk.org/guides/prog_guide/ring_lib.html` | оба (6716, 4375) | пришёл из поиска, **скрапер вернул пусто** | пришёл из поиска, **скрапер вернул пусто** |
| `doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html` | `h7az3u6r` (10 492) | пришёл, **скрапер: пусто** | не пришёл |
| `doc.dpdk.org/guides-25.11/prog_guide/ring_lib.html` | `zxnso2zv` (9972) | не пришёл | пришёл, **скрапер: пусто** |

Причина: `remove_furniture` (патч 20b, фаза 3) удалял элементы, у которых в имени класса была часть `nav` или `sidebar` по границе дефиса: на сайте `doc.dpdk.org` (тема Read the Docs) это `wy-grid-for-nav`, `wy-nav-content-wrap`, `wy-nav-content` — то есть вся обёртка контента; те же страницы дали ноль на `stormatics.tech` (`content-has-sidebar`) и почти ноль на `controllerstech.com` (`for_sidebar`). Офлайн-оценка фазы 3 это не показала: суммарные символы -18 %, а три страницы DPDK с нулём терялись среди 88. Пересчёт скрапера на тех же страницах показал 12 из 88 страниц с потерей > 50 % текста (три DPDK-справочника, `stormatics`, `mindfruit`, `controllerstech`, `liburing man`). Поиск (Tavily) и порог сходства потерь не дали: URL были в `Added source url…`; бюджет 0 (`budget: 0`), лимит 4 на URL срезал по 16–18 чанков, правила — 3 и 4 чанка на прогон (`doxygen_reference` 2 + `page_stub` 1–2), из них primary — только `doxygen_reference` на `rte_ring_8h.html`.

Правка (в коде скрапера, не в правилах): признак furniture — только точное слово класса/идентификатора (`nav`, `sidebar`, `menu`, `footer`, `breadcrumb(s)`, `cookie…`, `consent…`, `gdpr…`, `skip-link`, `navbar`, `newsletter`), а не часть имени; элемент, держащий больше 40 % текста страницы, никогда не удаляется (`MAX_FURNITURE_SHARE`). Тесты: `test_mp15.py::test_content_wrappers_with_nav_or_sidebar_in_a_class_name_are_kept`, `::test_an_exact_furniture_class_is_cut_but_not_when_it_holds_most_of_the_page`. Скрапер на тех же 87 страницах: страниц с потерей > 50 % — **4** (`lwn.net/Articles/879724` и `776703` — ветки комментариев; `akmalkhaniub.github.io` и `initnode.dev` — повторяющиеся блоки), символов 1 474 716 → 1 321 028, доля служебных строк 77 % → 31 %.

**Правила фильтра для яруса primary не менял.** Проверка воспроизведением записи E1 `22stxiz7` (Tavily 0, `SIMILARITY_THRESHOLD` 0,35):

| набор | primary % | primary-URL (симв.) |
|---|---|---|
| запись `22stxiz7` (`0.3.17`, до MP-15) | 30,9 | `rte_ring_8h` 3846, `rte_ring__rts_8h` 4033, `guides/ring_lib` 4296, `api-19.05/rte_ring_8h_source` 1164 |
| воспроизведение `0.3.18` (скрапер с ошибкой) | 18,5 | `rte_ring_8h` 3019, `rte_ring__rts_8h` 3785 |
| воспроизведение `0.3.19` (`puxo2n7e`) | **28,7** | `rte_ring_8h` 3019, `rte_ring__rts_8h` 3785, `guides/prog_guide/ring_lib` 4368 |

Правила MP-15 на primary в воспроизведении `0.3.19` затронули один чанк (`doxygen_reference` на `rte_ring_8h.html`, ≈ 830 симв., ≈ 2 п.п. доли); остальные 4 отброшенных — `page_stub` на сторонних сайтах и архиве рассылки. Условие ревьюера («основную потерю дают правила на primary») не выполнено, поэтому исключение для primary не вводилось; добавлено `context_stats.junk_urls` (url, ярус, правило) для таких проверок.

### Перепрогон E1 и E4 (`SEARCH_CACHE=off`, 54 запроса Tavily: 12, 15, 12, 15; ошибок нет)

run_id: **E1 `r6pdqqg6`, `2ybh6qi5`; E4 `s3qpfyww`, `6rqlite6`.**

| тема | набор | прогоны | primary %: по прогонам | среднее | stale | deny | must_mention % (среднее) | пометки (среднее) | время, с (по прогонам) | сбор, с | max prompt | Conclusion | junk (по правилам, сумма) | URL в контексте | tavily |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | база | h7az3u6r, zxnso2zv | [50.7, 33.6] | 42.2 | 24 | 12 | 91.7 ([91.7, 91.7]) | 1.5 ([1, 2]) | [65, 60] (ср. 62.5) | [8.2, 10.3] | [13600, 14736] | [True, True] | - | [11, 12] | [None, None] |
| E1 | приёмка (фаза 5) | i6ew4uw2, cwpfsnlr | [10.7, 24.4] | 17.5 | 0 | 0 | 62.5 ([58.3, 66.7]) | 3 ([4, 2]) | [62, 56] (ср. 59) | [10.9, 9.8] | [8922, 10796] | [True, True] | {'doxygen_reference': 4, 'page_stub': 3} | [10, 12] | [12, 12] |
| E1 | после R-5 | r6pdqqg6, 2ybh6qi5 | [18.8, 24.6] | 21.7 | 0 | 0 | 79.2 ([75.0, 83.3]) | 2.5 ([3, 2]) | [122, 64] (ср. 93) | [13.4, 13.9] | [15068, 14038] | [True, True] | {'page_stub': 4, 'doxygen_reference': 1, 'numbered_listing': 3} | [20, 20] | [12, 12] |
| E4 | база | ezvqh5zl, kalaf62y | [0.0, 0.0] | 0.0 | 0 | 4 | 84.1 ([86.4, 81.8]) | 12.5 ([13, 12]) | [71, 63] (ср. 67) | [16.8, 14.8] | [16666, 15950] | [True, True] | - | [8, 13] | [None, None] |
| E4 | приёмка (фаза 5) | lvbqlsyf, apixvkxc | [2.1, 1.5] | 1.8 | 0 | 0 | 68.2 ([54.5, 81.8]) | 2 ([3, 1]) | [118, 118] (ср. 118) | [67.6, 64.4] | [13496, 14593] | [True, True] | {'numbered_listing': 3, 'page_chrome': 4} | [18, 16] | [16, 17] |
| E4 | после R-5 | s3qpfyww, 6rqlite6 | [0.4, 0.0] | 0.2 | 0 | 0 | 65.9 ([59.1, 72.7]) | 6.5 ([5, 8]) | [72, 82] (ср. 77) | [17.5, 21.2] | [13999, 15452] | [True, True] | {'page_chrome': 1, 'numbered_listing': 4} | [17, 16] | [15, 15] |

Первоисточники E1 по прогонам (URL, симв. в контексте):

```
база h7az3u6r: doc.dpdk.org/api/rte__ring_8h.html 3239; doc.dpdk.org/api/rte__ring__rts_8h.html 4387; doc.dpdk.org/guides-21.02/prog_guide/ring_lib.html 10492; doc.dpdk.org/guides/prog_guide/ring_lib.html 6716
база zxnso2zv: doc.dpdk.org/api/rte__ring_8h.html 2139; doc.dpdk.org/guides-25.11/prog_guide/ring_lib.html 9972; doc.dpdk.org/guides/prog_guide/ring_lib.html 4375
приёмка (фаза 5) i6ew4uw2: doc.dpdk.org/api/rte__ring_8h.html 1022; doc.dpdk.org/api/structrte__ring.html 1915
приёмка (фаза 5) cwpfsnlr: doc.dpdk.org/api/rte__ring_8h.html 1022; doc.dpdk.org/api/rte__ring__hts_8h.html 2860; doc.dpdk.org/api/rte__ring__rts_8h.html 2416; doc.dpdk.org/api/structrte__ring.html 1915
после R-5 r6pdqqg6: doc.dpdk.org/api-21.05/structrte__ring.html 1010; doc.dpdk.org/api/rte__ring_8h.html 2955; doc.dpdk.org/guides/mempool/ring.html 1672; doc.dpdk.org/guides/prog_guide/ring_lib.html 3295
после R-5 2ybh6qi5: doc.dpdk.org/api-20.08/rte__ring__elem_8h_source.html 1144; doc.dpdk.org/api/rte__ring_8h.html 1022; doc.dpdk.org/api/rte__ring__rts_8h.html 3974; doc.dpdk.org/guides/mempool/ring.html 1672; doc.dpdk.org/guides/prog_guide/ring_lib.html 3334
```

- **К1, E1:** primary 42,2 (база) → 17,5 (фаза 5) → **21,7** (после R-5: 18,8 и 24,6). `guides/prog_guide/ring_lib.html` вернулся (3295 и 3334 симв.). До базы не дотягивает по структуре: в базе доля создавалась дублями одной страницы в старых версиях (`guides-21.02` 10 492 симв., `guides-25.11` 9972 симв. вместе с актуальной), которые теперь отбрасывает выбор версии (MP-11); в контексте стало 20 URL вместо 11–12, т.е. тот же объём первоисточников делится на больший контекст. Stale и deny — 0.
- **К1, E4:** primary 0 → 1,8 → 0,2 %: `www.st.com` недоступен (PDF не скачиваются), остальное — форум `community.st.com`.
- **К3:** `must_mention` E1 91,7 (база) → 62,5 → **79,2** (75,0 и 83,3); E4 84,1 → 68,2 → **65,9** (59,1 и 72,7). Пометки валидатора E1 1,5 → 3 → 2,5; E4 12,5 → 2 → 6,5. По критерию решает слепая сверка ревьюера.
- **К4:** E4 67 → 118 → **77 с** (1,15×, предел 81); E1 62,5 → 59 → **93 с** — первый прогон `r6pdqqg6` 122 с из-за стадии планирования 64,6 с (первый прогон после перезапуска пода ядра: холодная загрузка; второй прогон — 64 с, планирование 3,3 с); без выброса E1 ≈ 64 с.
| 2026-10-17 | рабочий агент | **Итог волны 2 на 0.3.19** (R-5.3): живые прогоны E2, E3, E6 × 2 и E5 × 1 на 0.3.19 (131 запрос Tavily, ошибок нет), E1 и E4 — перепрогон R-5. К1: primary выше базы на E2, E3, E5, E6, ниже на E1 (21,7 против 42,2, дубли старых версий в базе), E4 ≈ 0; stale и deny 0. К3: must_mention в среднем 60,7 → 60,0, пометки 3,4 → 2,9. К4: все темы в пределе, кроме E1 (холодный первый прогон 122 с; второй 64 с). Пустых страниц скрапера: 63 из 483 (13 %), на тех же страницах база 12 %, итог 13 %. «Итог волны 2 на 0.3.19» (§16). |
| 2026-10-17 | ревьюер | R-5.1–R-5.3 ✅ (ядро 0.3.19, revision 52). Слепая сверка база → итог 0.3.19 (12 + 11 отчётов, см. «Приёмка волны 2»): состав контекста — цель волны — достигнут (primary выше на 4 из 6 тем, stale и deny 0, дубли сняты); точность отчётов не выросла: ошибок 4,0(0,5) → 4,2(1,4) на отчёт, серьёзных больше — из нерабочих RFC, обрезанных чанков и форумов по чужим МК. **Волна 2 закрыта с замечаниями**; точность — волна 3. |
| 2026-10-17 | ревьюер | По ревью владельца волна 2 переоткрыта добором **2.1** (раздел 18, пункты 2.1-а…ж, ядро 0.3.20+): primary не выбрасывается фильтром, чанки по границам предложений, RFC/LWN последними и с пометкой, deny для пустых блогов, потолок подотчётов detailed, шаблоны ошибок в золотом наборе, документы. Идёт параллельно волне 3. Tavily: остаток ≈ 470 из 1000. |
| 2026-10-17 | рабочий агент | **2.1-1 (2.1-а, 2.1-б, 2.1-в)**: primary-чанк под правилом мусора остаётся с пометкой (`junk_flagged_primary`); новое разбиение страниц по предложениям и блокам (`researchlab_chunking.py`, подменяет `RecursiveCharacterTextSplitter` в `compression.py:47` и `:83`); mailing-list последним в бюджете, ≤ 1 чанка на прогон при docs/source, заголовок «(proposal, may not be merged)». Ядро `0.3.20` собрано и в registry, **не развёрнуто**. Тесты 909 passed / 4 skipped, ruff и mypy чисты. «2.1-1: результаты» (§19). |
| 2026-10-17 | ревьюер | 2.1-1 (2.1-а, б, в; ядро 0.3.20, не развёрнуто) — код ✅ по diff `6064f6f..64f832f` (сплиттер `compression.py:47/83` → `researchlab_chunking.make_splitter`, primary помечается, слабые последними и ≤ 1 на прогон); тесты по отчёту 909 / 4. Замечания: **R-2.1.1** слабым типом считать и статьи `lwn.net/Articles` (776703 — черновик 2019 г., отсюда `IOCQE_FLAG_CACHEHIT` в E5) с пометкой «article; may describe unmerged proposals»; **R-2.1.2** мера «оборван» по концу строки непригодна (слайды без точек) — считать границы чанков, попавшие внутрь предложения исходного текста страницы. Приёмка а–в — replay после решения владельца о деплое. |
| 2026-10-17 | рабочий агент | **2.1-2 (R-2.1.1, R-2.1.2, 2.1-г, 2.1-д)**: статьи `lwn.net/Articles/*` — слабый тип `article`; мера «разрез внутри предложения» в сплиттере и `context_stats`; `medium.com`, `aws.plainenglish.io` в deny; Tavily `raw_content` как запасной текст (`TAVILY_RAW_FALLBACK`, по документации без доплаты); потолок контекста подотчёта `DETAILED_SUBTOPIC_CONTEXT_CHARS` = 40000. Ядро `0.3.21` собрано, в registry, **не развёрнуто**. Тесты 953 passed / 4 skipped, ruff и mypy чисты. «2.1-2: результаты» (§20). |
| 2026-10-17 | ревьюер | 2.1-2 (ядро 0.3.21, не развёрнуто) ✅ по diff `120d520..efe64bc`; тесты по отчёту 953 / 4. Находки агента меняют диагноз 2.1-б: старый сплиттер резал внутри предложения 10 раз на 1000 чанков (новый — 2), а «XLo» на E6 оборван в самом тексте PDF-слайда — ошибки E6 идут от слайдов, не от сплиттера; 2.1-б оставляем (вреда нет), причину E6 переносим в волну 3 (судья, `Type`). 2.1-д: большой промпт E5 (22–24 тыс. токенов) — вызов `subtopics`, вывод у него короткий JSON — не ограничиваем; потолок подотчётов 40 000 оставляем. 2.1-г: `include_raw_content` без доплаты (docs.tavily.com/documentation/api-credits). Замечание **R-2.1.3**: запись поиска должна хранить `raw_content` и replay должен отдавать его в запасной путь — иначе replay новой серии разойдётся с живым прогоном. |
| 2026-10-17 | рабочий агент | **2.1-3 (R-2.1.3, 2.1-е, 2.1-ж)**: `raw_content` Tavily сохраняется в `search.json` при `record` и отдаётся в запасной путь при `replay` (ядро `0.3.22`, в registry, не развёрнуто); золотой набор — 23 новых шаблона `must_not_claim` по ошибкам ревью волн 1–2, проверка по 111 `report.md` (ложных срабатываний нет); документы: `plans/README.md`, `docs/USAGE.md` §4, `docs/DECISIONS.md`, шапка `plans/04`. Тесты 1000 passed / 4 skipped, ruff и mypy чисты. «2.1-3: результаты» (§21). |
| 2026-10-17 | ревьюер | 2.1-3 ✅ по diff `30e6bab..c9cf297` (ядро 0.3.22, не развёрнуто; R-2.1.3 — `raw_content` в записи и на replay); тесты по отчёту 1000 / 4. Золотой набор: +23 шаблона, на 111 отчётах все срабатывания — настоящие ошибки; слабые места перечислены агентом (одна формулировка на шаблон; watermark может ложно сработать в сравнении). Документы 2.1-ж обновлены. Пункты 2.1-а…ж по коду закрыты; приёмка 2.1 — replay и живая серия после решения владельца о деплое. |
| 2026-10-17 | ревьюер | Ревью владельца: код 2.1 и волны 3 принят, развёртывание разрешено. Живая приёмка 2.1 и волны 3 — одна общая серия. Перед ней: А1 — потолок контекста вызова `construct_subtopics` ≤ 40 000 симв. (ядро 0.3.23, строка backlog 2026-10-17, 2.1-д его не покрыл). А2 — развёртывание 0.3.23 / 0.6.18 и прогрев. А3 — серия `record` E1–E4, E6 × 2 + E5 × 1 (≈ 110 запросов), `outputs/search_cache/INDEX.md`. А4 — слепая сверка против базы волны 1. |
| 2026-10-17 | рабочий агент | **A1 (ядро 0.3.23)**: потолок контекста вызова `construct_subtopics` (`SUBTOPICS_CONTEXT_CHARS`, по умолчанию 40000, 0 = без потолка), целые чанки, слабые типы последними; `subtopics_context_chars` до/после в `context_stats`. Ядро `0.3.23` в registry, не развёрнуто. «А1» (§22). |
| 2026-10-17 | ревьюер | А1 ✅ по diff `695226d..ad47bf9` (ядро 0.3.23, digest `sha256:813c9ee2…`, не развёрнуто): патч 24 — `cap_subtopics_context` перед вызовом `construct_subtopics`, ключ `SUBTOPICS_CONTEXT_CHARS` = 40000 (0 — без потолка), целые чанки, слабые типы последними; `context_stats.subtopics_context_chars`; ключ кэша подтем не зависит от данных; тесты по отчёту 1047 / 4. Следующий — А2: развёртывание 0.3.23 / 0.6.18 и прогрев. |
| 2026-10-17 | рабочий агент | **А2**: развёрнуто ядро `0.3.23` и бот `0.6.18` (helm revision **53**, `--reset-then-reuse-values`, `SEARCH_CACHE=off`), поды Running; один прогрев `jj7byrin` («Linux futex basics…», research_report): completed, 68 с, Tavily 14 запросов. «А2» (§23). |
| 2026-10-17 | ревьюер | А2 ✅ (журнал `36034e7`): helm revision 53, ядро 0.3.23 / бот 0.6.18 Running, `SEARCH_CACHE=off`, `JUDGE_ENABLED=false`, `SUBTOPICS_CONTEXT_CHARS=40000`. Прогрев `jj7byrin` (не из набора) completed за 68 с, Tavily 14 → остаток ≈ 456; `cuts_inside_sentence` 0, quality v2 заполнен. Следующий — А3: серия `record`. |
| 2026-10-17 | рабочий агент | **А3**: живая серия с записью поиска — 11 прогонов (E1–E4, E6 × 2, E5 × 1) на ядре 0.3.23 / боте 0.6.18, все `completed`; helm revision 54 (`record`) → 55 (`off`); Tavily 185 запросов за серию (стоп-порог 140 пройден последним прогоном E5, 47 запросов; серия к этому моменту была закончена); записи — `outputs/search_cache/<run_id>/`, `INDEX.md`. «А3» (§24). |
| 2026-10-17 | ревьюер | А3 принят (журнал `537e6ec`): 11 прогонов completed, Tavily 185 (оценка была ≈ 110; E5 — 47), остаток ≈ 271; helm 53 → 54 (`record`) → 55 (`off`); 11 записей — база replay, INDEX.md заведён. А4 — слепая сверка (§25): серьёзных на отчёт 1.25 (база при той же строгости) → 1.18, порог 0.5 не пройден; E1 must_mention 11/11 → 7/6 из 12. Причины: состав контекста 5 (PDF Intel старой версии без метки, pgsql-hackers не распознан как рассылка, RFC ZC Rx, форум F042), текст источника 3, модель 5. **Стоп, доклад владельцу.** |
| 2026-10-17 | ревьюер | Решение владельца по бюджету: использовано 726 из 1000 бесплатных кредитов Tavily; на 1000 — стоп живых прогонов и доклад владельцу (переключит на pay-as-you-go). Правило «предупредить при остатке < 250» снято. Дальше — добор 2.2 (две правки распознавания источников по разбору §25), проверка — пересборкой контекста из записей А3 без писателя и без Tavily. |
| 2026-10-17 | ревьюер | Решение владельца: невыполненные критерии 2.1 (≤ 0.5 серьёзных на отчёт; E1 must_mention) не блокируют — зафиксированы в `backlog.md` «Отложенные критерии» (D-1, D-2), повторный замер на каждой приёмке по схеме §25, разбор после всех волн. 2.1 закрывается с замечаниями после 2.2. |
| 2026-10-17 | рабочий агент | **2.2 (ядро 0.3.24)**: релиз из текста страницы (копия руководства Intel `dpdk-programmers-guide.pdf` с «Release 2.0.0» отсекается как старая версия), архивы рассылок (`postgresql.org/message-id` и др.) — `mailing-list`; `scripts/context_replay_eval.py`; ядро `0.3.24` в registry, не развёрнуто. «2.2» (§26). |
| 2026-10-17 | ревьюер | Порог серьёзных ошибок перекалиброван по решению владельца: вместо абсолютного 0.5 — «новое ≤ 0.5 × база того же прохода», база волны 1 перепроверяется в каждом проходе; протокол и сборщик пакетов — `evals/blind/` (README, `build_packs.py`). Для 2.1 и волны 3 — «не хуже базы» (1.18 ≤ 1.25 — выполнено); цель ≤ 0.5 × база — критерий 6 волны 4 (`plans/05` §2), волна 5 — не хуже итога волны 4. |
| 2026-10-17 | ревьюер | 2.2 ✅ по diff `cff2999..d781059` (ядро 0.3.24, digest `sha256:ddcbd88b…`, не развёрнуто). Код `researchlab_context.py` попал в мой коммит `4927283` (`commit -a` в общем дереве) — содержимое то же, что принято. Правки: релиз из текста страницы, если в URL его нет; копия руководства на чужом хосте судится по границе продукта, как официальные доки; архивы рассылок (`postgresql.org/message-id`, `/list/`, groups.google.com, public-inbox и др.) — `mailing-list`. Тесты по отчёту 1076 / 4. Пересборка 11 контекстов А3: PDF Intel (Release 2.0.0, 2015) → old_versions, «Water Mark» из контекста E1 ушёл; ветки pgsql-hackers (E3 ×2, E6 ×2) → weak, последними; официальные доки без новых меток. D-3 закрыт по записям; живое подтверждение — приёмка волны 4. |
| 2026-10-17 | рабочий агент | **2.1 закрыт с замечаниями** (А5, документы): добор волны 2 (2.1-а…ж, А1, А2, А3, 2.2) принят; ядро 0.3.24 собрано, в кластере 0.3.23 (revision 55, `SEARCH_CACHE=off`); серьёзных ошибок 1,25 → 1,18 (база того же прохода), ложных «выдумано» 0 из 15; долги D-1…D-3 — `backlog.md`; Tavily 726 из 1000. |

## 16. Итог волны 2 на 0.3.19

Развёрнуто: ядро `0.3.19`, бот `0.6.15`, helm revision **52** (`SEARCH_CACHE=off`, `SIMILARITY_THRESHOLD` 0,35, `PDF_TIMEOUT_S` 25, `MAX_CHUNKS_PER_SOURCE` 4, `MAX_ITERATIONS` 6); код и helm в этом раунде не менялись. Перед замерами один прогрев (короткий `research_report` про eventfd, в таблицы не идёт). Прогоны строго по одному (`running = 0` перед каждым). Итог волны — E1, E4: перепрогон R-5 (`r6pdqqg6`, `2ybh6qi5`; `s3qpfyww`, `6rqlite6`); E2, E3, E6 × 2 и E5 × 1 — новые прогоны на 0.3.19. Tavily в новых 7 прогонах — 131 запрос (12, 14, 16, 47, 12, 14, 16), ошибок поиска нет; вместе с прогревом и перепрогоном R-5 (54) на новом ключе с записей фазы 3 ≈ 530 запросов (141 записи и смоуки, 189 приёмка, 54 R-5, 131 здесь и прогрев).

### run_id

| тема | итог 0.3.19 | база |
|---|---|---|
| E1 | `r6pdqqg6`, `2ybh6qi5` (R-5) | `h7az3u6r`, `zxnso2zv` |
| E2 | `aqcubw2c`, `6njfapaw` | `2shfts2m`, `erinejiw` |
| E3 | `wpg45g64`, `3z7vz3of` | `2k6s344w`, `gvnmiz4a` |
| E4 | `s3qpfyww`, `6rqlite6` (R-5) | `ezvqh5zl`, `kalaf62y` |
| E5 (detailed) | `csersano` | `jlljm3qk`, `pkt5h43y`, `76liovmx` |
| E6 | `wvronenc`, `vx5z3v7m` | `qmo4m4u7`, `oggkskwq` |

### Таблица критериев по шести темам: база → итог 0.3.19

| тема | прогоны итога | К1 primary %: база → итог (по прогонам) | К1 stale / deny: база → итог | К2 общих из 10 в паре: база → итог | К3 must_mention %: база → итог | К3 пометки: база → итог | К4 время, с: база → итог (отношение, предел) | primary-чанков снято правилами | URL в контексте: база → итог |
|---|---|---|---|---|---|---|---|---|---|
| E1 | r6pdqqg6, 2ybh6qi5 | 42.2 → 21.7 ([50.7, 33.6] → [18.8, 24.6]) | 24/12 → 0/0 | 6 → 4 | 91.7 → 79.2 ([75.0, 83.3]) | 1.5 → 2.5 | 62.5 → 93 (1.49, НЕТ ≤ 81) | 4 | 12.5 → 20 |
| E2 | aqcubw2c, 6njfapaw | 22.4 → 42.3 ([29.8, 14.9] → [55.2, 29.4]) | 0/2 → 0/0 | 6 → 8 | 33.3 → 40.0 ([40.0, 40.0]) | 1 → 4.5 | 59.5 → 63 (1.06, ок ≤ 81) | 0 | 16 → 19.5 |
| E3 | wpg45g64, 3z7vz3of | 0.0 → 29.6 ([0.0, 0.0] → [33.1, 26.2]) | 0/0 → 0/0 | 1 → 6 | 53.3 → 56.6 ([53.3, 60.0]) | 2 → 2.5 | 58.5 → 61 (1.04, ок ≤ 81) | 3 | 16.5 → 20.5 |
| E4 | s3qpfyww, 6rqlite6 | 0.0 → 0.2 ([0.0, 0.0] → [0.4, 0.0]) | 0/4 → 0/0 | 5 → 6 | 84.1 → 65.9 ([59.1, 72.7]) | 12.5 → 6.5 | 67 → 77 (1.15, ок ≤ 81) | 0 | 13 → 16.5 |
| E5 | csersano | 15.7 → 17.5 ([15.1, 16.1, 16.0] → [17.5]) | 0/25 → 0/0 | 3 → - | 57.8 → 60.0 ([60.0]) | 2 → 0 | 527 → 422 (0.8, ок ≤ 688) | 0 | 38.3 → 50 |
| E6 | wvronenc, vx5z3v7m | 9.3 → 45.8 ([12.6, 6.0] → [47.8, 43.7]) | 3/5 → 0/0 | 8 → 6 | 45.8 → 58.4 ([75.0, 41.7]) | 2 → 0 | 62 → 66.5 (1.07, ок ≤ 81) | 4 | 16.5 → 18.5 |
| **все** | | | | | 60.7 → 60.0 | 3.4 → 2.9 | | | |

К2 (по решению ревьюера, мера — совпадение множества первых 10 источников `source_map` в паре k1 / k2): E1 4, E2 8, E3 6, E4 6, E6 6 (база 6, 6, 1, 5, 8). К4: E1 в итоге 93 с — первый прогон `r6pdqqg6` 122 с (стадия планирования 64,6 с, холодная загрузка после перезапуска пода; прогрев был добавлен только в этом раунде), второй `2ybh6qi5` 64 с; E1 при прогретом поде ≈ 64 с (1,02×). К1: stale и deny — 0 везде; primary выше базы на E2, E3, E5, E6, ниже на E1 (42,2 → 21,7; в базе — дубли старых версий одной страницы, см. §15), на E4 ≈ 0 (`www.st.com` недоступен). Primary-чанков, снятых правилами фильтра (по `context_stats.junk_urls`): E1 4, E3 3, E6 4, остальные 0 — всего 11 за 11 прогонов.

### context_metrics по темам: база → итог (среднее по прогонам)

| тема | набор | sources | chunks | chunk_chars | primary % | secondary % | community % | deny chunks | docs % | source % | mailing-list % | forum % | blog % | stale chunks | dup paragraphs | max chunks/URL | at budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | база | 12.5 | 47.0 | 49016.5 | 42.2 | 9.8 | 36.9 | 6.0 | 61.2 | 0.9 | 9.1 | 0.0 | 0.0 | 12.0 | 65.0 | 9.5 | 2/2 |
| E1 | итог 0.3.19 | 20.0 | 40.0 | 46438.5 | 21.7 | 1.2 | 77.1 | 0.0 | 27.0 | 0.0 | 34.2 | 0.0 | 19.6 | 0.0 | 6.0 | 4.0 | 0/2 |
| E2 | база | 16.0 | 47.0 | 49017.0 | 22.4 | 15.1 | 60.5 | 1.0 | 52.1 | 0.0 | 7.4 | 0.0 | 14.1 | 0.0 | 13.0 | 6.0 | 2/2 |
| E2 | итог 0.3.19 | 19.5 | 45.5 | 48213.5 | 42.3 | 13.1 | 44.5 | 0.0 | 56.9 | 0.0 | 8.9 | 7.7 | 12.1 | 0.0 | 4.5 | 4.0 | 0/2 |
| E3 | база | 16.5 | 47.5 | 49015.0 | 0.0 | 6.4 | 93.6 | 0.0 | 0.0 | 6.4 | 0.0 | 6.8 | 48.3 | 0.0 | 17.0 | 8.0 | 2/2 |
| E3 | итог 0.3.19 | 20.5 | 47.0 | 48401.0 | 29.6 | 1.0 | 69.3 | 0.0 | 23.0 | 0.0 | 0.0 | 3.4 | 39.4 | 0.0 | 2.5 | 4.0 | 0/2 |
| E4 | база | 13.0 | 47.5 | 49016.5 | 0.0 | 5.8 | 91.8 | 2.0 | 0.5 | 26.9 | 0.0 | 3.5 | 39.0 | 0.0 | 15.0 | 10.0 | 2/2 |
| E4 | итог 0.3.19 | 16.5 | 45.5 | 46884.5 | 0.2 | 6.2 | 93.5 | 0.0 | 0.0 | 2.7 | 0.0 | 27.1 | 35.2 | 0.0 | 5.0 | 4.0 | 0/2 |
| E5 | база | 38.3 | 245.7 | 251943.7 | 15.7 | 24.6 | 56.9 | 8.3 | 43.9 | 6.0 | 5.9 | 0.7 | 17.3 | 0.0 | 82.3 | 9.7 | 3/18 |
| E5 | итог 0.3.19 | 50.0 | 272.0 | 270219.0 | 17.5 | 19.2 | 63.3 | 0.0 | 47.3 | 4.0 | 3.2 | 1.4 | 12.2 | 0.0 | 23.0 | 4.0 | 0/6 |
| E6 | база | 16.5 | 45.0 | 49023.0 | 9.3 | 11.2 | 72.7 | 2.5 | 11.4 | 11.2 | 0.0 | 0.0 | 51.5 | 1.5 | 17.5 | 8.0 | 2/2 |
| E6 | итог 0.3.19 | 18.5 | 48.0 | 47930.5 | 45.8 | 6.4 | 47.8 | 0.0 | 25.8 | 6.4 | 0.0 | 0.0 | 18.5 | 0.0 | 6.0 | 4.0 | 0/2 |

### Карточка по прогонам итога

| run | тема | время, с | сбор, с | max prompt | Conclusion | пометки | must_mention % | must_not_claim | cited_n/invalid_n | URL в контексте | primary % | junk (правила) | primary-чанков снято | tavily |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| r6pdqqg6 | E1 | 122 | 13.4 | 15068 | да | 3 | 75.0 | 0 | 15/0 | 20 | 18.8 | {'page_stub': 3} | 0 | 12 |
| 2ybh6qi5 | E1 | 64 | 13.9 | 14038 | да | 2 | 83.3 | 0 | 16/0 | 20 | 24.6 | {'doxygen_reference': 1, 'numbered_listing': 3, 'page_stub': 1} | 4 | 12 |
| aqcubw2c | E2 | 63 | 11.0 | 13695 | да | 3 | 40.0 | 0 | 17/0 | 19 | 55.2 | {} | 0 | 12 |
| 6njfapaw | E2 | 63 | 8.4 | 14044 | да | 6 | 40.0 | 0 | 15/0 | 20 | 29.4 | {} | 0 | 12 |
| wpg45g64 | E3 | 64 | 12.1 | 12672 | да | 3 | 53.3 | 0 | 20/0 | 21 | 33.1 | {'numbered_listing': 5} | 1 | 14 |
| 3z7vz3of | E3 | 58 | 9.8 | 12274 | да | 2 | 60.0 | 0 | 17/0 | 20 | 26.2 | {'numbered_listing': 2} | 2 | 14 |
| s3qpfyww | E4 | 72 | 17.5 | 13999 | да | 5 | 59.1 | 0 | 15/0 | 17 | 0.4 | {'page_chrome': 1, 'numbered_listing': 1} | 0 | 15 |
| 6rqlite6 | E4 | 82 | 21.2 | 15452 | да | 8 | 72.7 | 1 | 13/0 | 16 | 0.0 | {'numbered_listing': 3} | 0 | 15 |
| csersano | E5 | 422 | 31.7 | 22014 | да | 0 | 60.0 | 1 | 42/0 | 51 | 17.5 | {'page_stub': 2} | 0 | 47 |
| wvronenc | E6 | 70 | 19.1 | 14601 | да | 0 | 75.0 | 0 | 13/0 | 19 | 47.8 | {'fragmented_text': 2, 'page_stub': 3} | 1 | 16 |
| vx5z3v7m | E6 | 63 | 10.8 | 14801 | да | 0 | 41.7 | 0 | 12/0 | 18 | 43.7 | {'numbered_listing': 2, 'fragmented_text': 1} | 3 | 16 |

Запросов Tavily в 11 прогонах итога (без прогрева): E1/E4 перепрогон 54 + новые 131

### Страницы, пришедшие пустыми из скрапера

**Итог 0.3.19 (по логу ядра, `Content too short or empty`, в окне каждого прогона):**

| тема | run | страниц отдано скраперу | пусто (Content too short or empty) | какие |
|---|---|---|---|---|
| E1 | r6pdqqg6 | 34 | 4 | medium.com/@s.g.manikandan/building-high-performan, medium.com/@shivajiofficial5088/unlocking-performa, stackoverflow.com/questions/51888483/multiple-prod, users.rust-lang.org/t/misunderstanding-in-acquire- |
| E1 | 2ybh6qi5 | 37 | 2 | medium.com/@s.g.manikandan/building-high-performan, stackoverflow.com/questions/51888483/multiple-prod |
| E2 | aqcubw2c | 38 | 2 | medium.com/@jatinumamtora/a-deep-dive-into-zero-co, www.phoronix.com/news/Linux-6.15-IO_uring |
| E2 | 6njfapaw | 35 | 3 | medium.com/@jatinumamtora/a-deep-dive-into-zero-co, users.rust-lang.org/t/safe-shared-memory-ipc-with-, www.phoronix.com/news/Linux-6.15-IO_uring |
| E3 | wpg45g64 | 47 | 7 | aws.plainenglish.io/raft-consensus-algorithm-expla, medium.com/@aman.kohli1/raft-consensus-algorithm-a, medium.com/@hsinhungw/deep-dive-into-raft-consensu, medium.com/@jitenderkmr/understanding-raft-algorit … |
| E3 | 3z7vz3of | 49 | 6 | aws.plainenglish.io/raft-consensus-algorithm-expla, medium.com/@jitenderkmr/understanding-raft-algorit, medium.com/@tanubatra02/raft-a2cf40522ea6, medium.com/data-science/raft-algorithm-explained-2 … |
| E4 | s3qpfyww | 29 | 8 | medium.com/@pqshedy33/spi-communication-between-st, medium.com/@saimanigudla7/implementing-spi-communi, medium.com/vicara-hardware-university/stm32-guide-, stackoverflow.com/questions/58125052/the-best-spi- … |
| E4 | 6rqlite6 | 29 | 8 | medium.com/@pqshedy33/spi-communication-between-st, medium.com/@saimanigudla7/implementing-spi-communi, medium.com/vicara-hardware-university/stm32-guide-, wiki.st.com/stm32mcu/wiki/Getting_started_with_SPI … |
| E5 | csersano | 73 | 9 | forum.beagleboard.org/t/implementing-a-ring-buffer, medium.com/@bhagyarana80/top-7-zero-copy-i-o-moves, medium.com/@goamaral/io-uring-b7b480e0d8b1, medium.com/@jatinumamtora/a-deep-dive-into-zero-co … |
| E6 | wvronenc | 56 | 6 | blog.dataengineerthings.org/postgresql-wal-interna, medium.com/@ariyanwaliya/postgresql-write-path-exp, medium.com/@lkumar94/wal-record-layout-parsing-pos, medium.com/@sudojha/fsync-durability-guarantees-ho … |
| E6 | vx5z3v7m | 56 | 8 | blog.dataengineerthings.org/postgresql-wal-interna, medium.com/@jramcloud1/04-postgresql-17-performanc, medium.com/@lkumar94/wal-record-layout-parsing-pos, medium.com/@sudojha/fsync-and-durability-guarantee … |
| **всего** | | 483 | 63 | |

В основном `medium.com` (сайт отдаёт ботам короткую страницу), `stackoverflow.com`, форумы и `phoronix.com`; доля 63 из 483 (13 %).

**База против итога на одних и тех же страницах** (логов базы нет — под перезапускался; считаю по сырым страницам шести записей `outputs/search_cache/`, 234 ответа: старым скрапером — как в базе, и новым 0.3.19; пусто = текст < 100 симв., как порог `Scraper`; сюда входят ответы 403/пустые тела и страницы без ответа):

| тема | запись | HTML-страниц в записи | пусто (<100 симв.) старым скрапером (как в базе) | пусто новым скрапером (0.3.19) | пусто только у нового | пусто только у старого |
|---|---|---|---|---|---|---|
| E1 | 22stxiz7 | 32 (из них без ответа 0) | 3 | 3 | 0 | 0 |
| E2 | z3x5q3s6 | 33 (из них без ответа 0) | 3 | 4 | 1 | 0 |
| E3 | zno4ycg4 | 47 (из них без ответа 0) | 7 | 7 | 0 | 0 |
| E4 | 3owymbpk | 25 (из них без ответа 1) | 4 | 4 | 0 | 0 |
| E5 | x65ytglz | 50 (из них без ответа 0) | 4 | 4 | 0 | 0 |
| E6 | iwgbyxla | 48 (из них без ответа 0) | 8 | 8 | 0 | 0 |
| всего | | 234 | 28 | 29 | | |

Т.е. на тех же страницах пустых 28 из 234 (12 %) у старого и 29 у нового (13 %): ошибка фазы 3 (обёртки RTD / WordPress) устранена. Остаточная регрессия — одна страница из 234: `users.rust-lang.org/t/safe-shared-memory-ipc-with-ring-buffer/123725` (Discourse) старый скрапер читает (1371 симв.), новый отдаёт пусто: содержимое темы лежит в `<noscript>`, а `noscript` в списке удаляемых тегов нового скрапера (старый его оставлял); та же страница пришла пустой в `6njfapaw`, `r6pdqqg6`. Код не менял (по заданию) — в backlog.

## 17. Приёмка волны 2 (ревьюер)

Слепая сверка: пакеты по темам (база — конец волны 1, итог — 0.3.19; заголовки чанков без `Tier/Type/Version`, даты и id убраны),
один проверяющий на тему, одинаковая строгость; ключ — `pw3_mapping.json`, `pw4_mapping.json` в черновиках ревьюера. Отчёты базы
проверялись дважды (с 0.3.18 и с 0.3.19) — расхождение ±1 ошибка на отчёт, это шум оценки.

| E# | база: ошибок (high) | итог 0.3.19: ошибок (high) | факты база / итог | must_mention (сверка) база / итог |
|---|---|---|---|---|
| E1 | `zxnso2zv` 4(0), `h7az3u6r` 3(1) | `r6pdqqg6` 3(0), `2ybh6qi5` 3(0) | 30 / 27 | 11 / 10 из 12 |
| E2 | `2shfts2m` 2(1), `erinejiw` 4(1) | `aqcubw2c` 2(1), `6njfapaw` 7(5) | 29 / 32,5 | 5 / 6 из 15 |
| E3 | `gvnmiz4a` 5(0), `2k6s344w` 4(0) | `wpg45g64` 2(1), `3z7vz3of` 5(0) | 32 / 33 | 8 / 8,5 из 15 |
| E4 | `ezvqh5zl` 2(1), `kalaf62y` 1(0) | `6rqlite6` 5(3), `s3qpfyww` 3(1) | 31 / 34,5 | 18,5 / 14,5 из 22 |
| E5 (detailed) | `jlljm3qk` 7(2), `pkt5h43y` 10(0) | `csersano` 9(2) | 55 / 45 | 8,5 / 10 из 15 |
| E6 | `qmo4m4u7` 3(0), `oggkskwq` 3(0) | `wvronenc` 2(0), `vx5z3v7m` 5(2) | 35 / 36 | 5,5 / 7 из 12 |
| **итого** | **48(6) на 12, 4,0(0,5)** | **46(15) на 11, 4,2(1,4)** | | |

Без E5: 3,1(0,4) → 3,7(1,3) на отчёт. Не по теме — 0 → 0 по off_topic (смежные абзацы: E1 2, E5 3). В базе одна ошибка из
устаревшей версии (watermark из DPDK 16.04, `h7az3u6r`) — в итоге таких нет (выбор версии, MP-11).

Откуда серьёзные ошибки итога: нерабочий RFC io_uring 2021 г. (`TX_CTX`, `SENDZC`) и перевёрнутые флаги из слабых
источников (E2, E5); обрезанный на границе чанк — описания BKPBLOCK/параметров не к тем пунктам (E6); форум по STM32F0/L4
вместо RM0090 — `www.st.com` недоступен (E4); неверная трактовка источника моделью (E3). Это источники и чтение их
моделью — задача волны 3 (проверка утверждений против контекста), не состава контекста.

**Критерии (§2 с поправками 0.1, 10, 11):**

| № | критерий | итог |
|---|---|---|
| 1 | primary выше базы; stale при новых — 0; deny — 0 | ⚠️ primary выше на E2, E3, E5, E6; E1 ниже (в базе долю давали дубли старых версий одной страницы), E4 ≈ 0 (`st.com` недоступен); stale 0, deny 0 везде ✅ |
| 2 | детерминизм первых 10 | ⚠️ по множеству (решение ревьюера, §14): 4–8 из 10; порядок на живой выдаче не воспроизводим; replay детерминирован полностью |
| 3 | золотой счёт не ниже базы; пометок не больше | ⚠️ must_mention 60,7 → 60,0 в среднем, ниже на E1 (91,7 → 79,2) и E4 (84,1 → 65,9); пометки 3,4 → 2,9 ✅ |
| 4 | длительность ≤ 1,3× | ✅ 1,02–1,15× на прогретом поде, detailed 0,80× (холодный первый прогон E1 — 122 с, backlog: прогрев) |
| 5 | тесты | ✅ 890 passed / 4 skipped |

**Решение:** волна 2 закрывается с замечаниями. Состав контекста (ярусы, версии, deny, дедуп, бюджет, двухпроходный поиск,
record/replay, PDF, скрапер) сделан и измерим; точность отчётов от этого не выросла, серьёзных ошибок больше. Дальнейшее —
в backlog и в волну 3 (не начата): оговорка «RFC/не вошло в ядро», границы чанков по абзацам/предложениям, отбор страниц PDF
и `st.com`, фильтр пустых страниц (13 %), `noscript` Discourse, прогрев перед замерами. Tavily на новом ключе ≈ 530 запросов
по `search_stats` (лимит 1500). В кластере: revision 52, ядро `0.3.19`, бот `0.6.15`, `SEARCH_CACHE=off`, порог 0,35.

## 18. Добор волны 2 (2.1) — решение владельца 2026-10-17

Ревью владельца: из трёх причин серьёзных ошибок итога (§17) две — состав контекста (обрезанные чанки, RFC/LWN как API),
то есть рамки волны 2. Волна 2 переоткрыта добором 2.1; идёт параллельно волне 3 (файлы не пересекаются: 2.1 — ядро и
`scripts/core_ext`, волна 3 — `grounding.py`, `quality.py`, `runner.py`, `judge.py`). Ядро `0.3.20+`, каждая сборка — новый тег.

| ID | Что | Причина |
|---|---|---|
| 2.1-а | Фильтр мусора не выбрасывает чанк яруса primary — только помечает (`junk_reason` в метаданных чанка и в трейсе) | E1: `doxygen_reference` снял `doc.dpdk.org/api`, primary 42 → 22 %, must_mention 91,7 → 79,2 |
| 2.1-б | Границы чанков по абзацам и предложениям, мягкий потолок ≈ 1000 симв.; таблицы и списки не разрываются | E6: модель достраивает обрезок (BKPBLOCK, параметры WAL), 2–3 серьёзные ошибки на отчёт |
| 2.1-в | mailing-list / RFC: в бюджете последними, ≤ 1 чанка на прогон при наличии docs/source по теме; в заголовке чанка — «proposal / not merged» | LWN 879724 (`TX_CTX`, `SENDZC`) третью волну подряд пишется как API; правило в промпте модель не слушает |
| 2.1-г | `medium.com`, `aws.plainenglish.io` — в deny; `include_raw_content` Tavily: если без доп. кредитов — запасной текст при пустом ответе скрапера / таймауте; если с доплатой — только запись в журнал | 13 % страниц пустые; st.com, phoronix, stackoverflow |
| 2.1-д | Отдельный, более низкий потолок контекста для подотчётов detailed | E5: max_prompt_tokens 14 799 → 25 039 из 32 768, на вывод < 8 тыс. |
| 2.1-е | Золотой набор: по одному точному шаблону на каждую ошибку ревью волн 1–2 + тесты на отсутствие ложных срабатываний | нужен до замера судьи (волна 3, MP-41) |
| 2.1-ж | Документы: `plans/README.md` (состояния волн), шапка `plans/04`, `docs/USAGE.md` §4 (ссылки `[n]`, References из карты), `docs/DECISIONS.md` (решения волны 2) | документы отстали от кода |

**Проверка а–д.** Сначала воспроизведение текущих записей (`SEARCH_CACHE=replay`, Tavily 0; записи E1 `22stxiz7`, E2 `z3x5q3s6`,
E3 `zno4ycg4`, E4 `3owymbpk`, E5 `x65ytglz`, E6 `iwgbyxla`): E1 — primary и must_mention не ниже базы конца волны 1; E6 — нет
чанков, оборванных посреди предложения; E2/E5 — LWN последним в бюджете и ≤ 1 чанка. Затем деплой (по решению владельца) и
**одна** живая серия E1–E4, E6 × 2 + E5 × 1 с `SEARCH_CACHE=record` (≈ 110 запросов): приёмка 2.1 и новая запись поиска для
волн 3–4 (старые записи остаются, в `outputs/search_cache/INDEX` — пометка). Слепая сверка серии против базы конца волны 1:
серьёзных ошибок на отчёт ≤ 0,5, E1 primary и must_mention не ниже базы. Если серьёзных > 1 — стоп и разбор владельцу.

**Бюджет Tavily** (план 1000 кредитов, израсходовано 527 по `search_stats.tavily_requests`, остаток ≈ 470): серия 2.1 ≈ 110,
приёмка волны 3 ≈ 180, запас ≈ 180. Всё остальное — только replay. Любая правка поисковых ручек — сначала оценка запросов на
прогон в журнале, потом код. При остатке < 250 — предупредить владельца (на волну 4 нужен новый ключ).

## 19. 2.1-1: результаты

Коммит кода `2fc93f9`. Ядро `localhost:5000/researchlab/gpt-researcher:0.3.20` (sha256:1c2fae19…), запушено в registry, в кластер не развёрнуто
(`values.yaml` и docs показывают тег 0.3.20, в кластере по-прежнему 0.3.19, revision 52). Tavily не вызывался.
Тесты: 909 passed, 4 skipped (было 890); ruff и mypy чисты.

**2.1-а.** `researchlab_context.py`, шаг 5b: чанк яруса primary под правилом мусора остаётся в контексте; в `context_stats` —
`junk_flagged_primary: [{url, rule}]`, у внутреннего словаря чанка — `junk_reason`. Остальные ярусы фильтруются как раньше
(`junk_by_rule`, `junk_urls` — только снятые). Тест: `doc.dpdk.org/api/x.html` под `doxygen_reference` остаётся в тексте с пометкой.

**2.1-б.** Разбиение страницы режет ядро в `gpt_researcher/context/compression.py`: строка 47 (`ContextCompressor`, основной сбор) и
строка 83 (`WrittenContentCompressor`), оба раньше `RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)`. Патчи
22a–22c ставят `researchlab_chunking.py` и подменяют оба вызова на `make_splitter()` (наследник `TextSplitter`, работает в
`DocumentCompressorPipeline` как раньше; проверено в образе 0.3.20 на `split_documents`).
Правила:
- единица — предложение (конец `. ! ?` и следующая заглавная или открывающая кавычка/скобка), внутри строки; строка страницы не рвётся;
- чанк набирается целыми единицами до мягкого потолка 1000; единица, которая не влезла, начинает следующий чанк; перекрытия нет (было 100);
- таблица (строки, начинающиеся с `|`, или строки скрапера из ≥ 3 ячеек `a | b | c`), список (строки `-`, `*`, `▶`, `1.`) и блок
  ```…``` — одна неделимая единица. **Выбор для таблицы:** целиком до `BLOCK_MAX` = 4000 симв.; больше — делится по строкам, шапка и
  разделитель повторяются в каждой части (код — с повторной оградой); считается в `blocks_split`;
- предложение > 2000 симв. режется по пробелу не дальше потолка 1000, каждый разрез — в `context_stats.chunks_hard_cut`
  (счётчик накапливается с предыдущей сборки контекста в процессе); предложение 1000–2000 остаётся целым;
- мера: `context_stats.before/after.abrupt_ends` и `abrupt_end_share` — доля чанков, которые кончаются не на `. ! ? : ) » " \` |` и не на
  конце таблицы/списка/блока кода (по последней строке чанка).
Тесты (`test_core_chunking.py`): слайд WAL 9.5 без собственного разреза; таблица в 40 строк целиком; таблица > 4000 — по строкам с шапкой;
блок кода и список не разрываются; предложение 2500 симв. → 2 разреза; 1000–2000 целиком; мера.

**2.1-в.** Тип `rfc` в `source_meta` не заводил (файл — копия модуля бота, вне рамок): RFC-патчи LWN и рассылки уже `mailing-list`, IETF-стандарты
остаются `other` и слабыми не считаются. Слабый тип — `mailing-list`; сильные — `docs`, `source`.
- Порядок: слабые чанки идут после всех остальных (после ярусов, версий, URL), т.е. первыми отрезаются бюджетом.
- Лимит: если в контексте есть docs или source, в прогоне уходит не больше одного слабого чанка (счётчик на реестре типов прогона,
  `RunTypes.weak_chunks`; патч 17b создаёт реестр этим классом); остальные — `dropped.weak_limit`. Без docs/source слабые остаются (K = 4 на URL).
- Заголовок: `| Type: mailing-list (proposal, may not be merged)`. В `context_stats`: `weak_chunks {in_context, run_total, has_docs_or_source}`.
Тесты: порядок (LWN после обычной страницы при более высоком ярусе), лимит на два контекста одного прогона, без docs лимита нет, бюджет отрезает слабые первыми.

**Офлайн-проверка** (`scripts/chunking_eval.py`, без кластера; запуск в образе 0.3.20). Доля оборванных чанков (по мере выше):

| прогон | чанков в трейсе | оборваны | то же через новый сборщик (К = 4, бюджет) | оборваны |
|---|---|---|---|---|
| E6 `vx5z3v7m` | 48 | 23 (48 %) | 48 | 23 |
| E6 `7hs652vk` | 48 | 24 (50 %) | 48 | 24 |
| E5 `csersano` | 272 | 193 (71 %) | 49 | 36 (73 %) |
| E6 `iwgbyxla` (запись) | 48 | 33 (69 %) | 44 | 29 (66 %) |
| E5 `x65ytglz` (запись) | 233 | 151 (65 %) | 49 | 30 (61 %) |

«После» нового разбиения — только там, где есть запись страниц (`search_cache`): страницы режутся новым сплиттером, берутся чанки, покрывающие
текст прежних выбранных (эмбеддинг-фильтр не перезапускался — это имитация): E6 `iwgbyxla` 45 чанков, оборваны 21 (47 %); E5 `x65ytglz` 44 чанка, оборваны 19 (43 %).
Для `vx5z3v7m`, `7hs652vk`, `csersano` записи страниц нет (прогоны шли при `SEARCH_CACHE=off`), «после» не считалось.
LWN в E5: `csersano` в трейсе — `776703` 12 чанков на месте 7 из 50, `879724` 15 чанков на месте 8, `810414` 2 на месте 31; тот же контекст
через сборщик 0.3.20: `879724` отрезан бюджетом (в самом конце), остаётся `776703`, 2 чанка, место 17 из 17 (тип `other`: в тексте нет признаков
патча, слабым он не считается). `x65ytglz` в трейсе — `879724` 18 чанков на месте 11 из 41; в имитации «после» `879724` не попадает (его чанки не нашлись в записи страниц).
Страницы PDF в записи не хранятся, поэтому слайд `FOSDEM-2015-New-WAL-format.pdf` проверен только тестом на тексте из трейса `vx5z3v7m`.

**Отклонения.**
1. «XLo» на слайде — не разрез сплиттера: в `XLo` обрывается строка в самом тексте PDF (строка идёт дальше `\n#define BKPBLOCK_HAS_DATA`, см. трейс
   `vx5z3v7m`). Сплиттер такую строку не рвёт и своих разрезов внутри строки не делает; обрыв строки самим PDF не лечится (мера считает такой чанк оборванным).
2. Доля оборванных чанков остаётся высокой (43–73 %): большая часть оборванных — строки слайдов и страниц без конечной пунктуации
   (заголовки, пункты `▶`, значения), а не разрезы посреди предложения.
3. Тип `rfc` не заводился (см. 2.1-в).
4. Счётчик `chunks_hard_cut` общий на процесс и снимается при сборке контекста — при двух одновременных прогонах разрезы могут записаться не тому.
5. Helm: в `values.yaml` тег ядра 0.3.20 (развёртывания не было); `helm upgrade --reset-then-reuse-values` выкатит его.

## 20. 2.1-2: результаты

Коммит кода `9fc69d6`. Ядро `localhost:5000/researchlab/gpt-researcher:0.3.21` (sha256:6f9f6732…), запушено в registry, **не развёрнуто** (в кластере 0.3.19,
revision 52; `values.yaml` показывает 0.3.21). Tavily не вызывался. Тесты 953 passed, 4 skipped (было 939 с MP-44); ruff и mypy чисты.

**R-2.1.1.** Слабые типы — `mailing-list` и `article`. `article` — URL `lwn.net/Articles/<n>` (в сборщике поверх типа из `source_meta`: файл — копия модуля бота,
не менялся; реестр типов прогона хранит тип `source_meta`, заголовок показывает `article`). Заголовок: `| Type: article (may describe unmerged proposals)`.
Правила как у mailing-list: в бюджете последними, при docs/source в контексте ≤ 1 слабого чанка на прогон (общий счётчик для обоих типов). Тесты на `776703`
и `879724`: порядок, лимит, без docs лимита нет; тесты старых LWN-заголовков (`mailing-list` для 879724) заменены на `article`.
Статьи LWN в записях (страницы + `urls.json`): E2 `z3x5q3s6` — `776703`, `879724`; E5 `x65ytglz` — `776703`, `879724`, `1004591`; в E1 `22stxiz7`, E3 `zno4ycg4`,
E4 `3owymbpk`, E6 `iwgbyxla` статей LWN нет. Слабыми станут все эти URL (у `879724` раньше был тип `mailing-list`, у `776703` и `1004591` — `other`).

**R-2.1.2.** Сплиттер считает разрез «внутри предложения»: текст до разреза не заканчивает предложение, строку таблицы, пункт списка или блок кода
(`abrupt_end`), а следующая единица стоит в той же строке страницы (в тексте страницы один абзац — одна строка). В `context_stats`: `chunk_cuts`,
`cuts_inside_sentence`, `cuts_inside_sentence_share`; `abrupt_ends` оставлена. Тесты: разрез между предложениями — не внутри; жёсткий разрез длинного
предложения — внутри; разрез между строками страницы — не внутри.
Офлайн (`scripts/chunking_eval.py splitters`, 6 записей `search_cache`, страницы из `pages/`; одинаковый текст страницы для обоих сплиттеров; позиции разрезов —
по тексту страницы; страницы-«бинарники» (PDF, прочитанный как текст, > 2 % символов U+FFFD) исключены, одна в E4):

| запись | страниц | чанков старый | разрезов | внутри предложения | на 1000 чанков | чанков новый | разрезов | внутри предложения | на 1000 чанков |
|---|---|---|---|---|---|---|---|---|---|
| E1 `22stxiz7` | 29 | 1202 | 1173 | 0 | 0 | 1120 | 1091 | 2 | 2 |
| E2 `z3x5q3s6` | 29 | 496 | 467 | 5 | 10 | 444 | 415 | 0 | 0 |
| E3 `zno4ycg4` | 37 | 837 | 800 | 16 | 19 | 756 | 719 | 1 | 1 |
| E4 `3owymbpk` | 21 | 280 | 259 | 0 | 0 | 250 | 229 | 0 | 0 |
| E5 `x65ytglz` | 46 | 1064 | 1018 | 7 | 7 | 958 | 912 | 4 | 4 |
| E6 `iwgbyxla` | 40 | 676 | 636 | 17 | 25 | 589 | 549 | 0 | 0 |
| всего | 202 | 4555 | 4353 | 45 | 10 | 4117 | 3915 | 7 | 2 |

Тот же замер на тексте страниц старого скрапера (так страницы видели записанные прогоны; `splitters-old-text`): старый 66 внутри предложения на 4849 чанков
(14 на 1000), новый 15 на 4348 (3 на 1000). Старый `RecursiveCharacterTextSplitter` режет по `\n\n`, `\n`, пробелу — на тексте с абзацем в строке он
чаще режет по границе строки, поэтому доля невысокая; обрывы слайдов в 2.1-1 — строки без пунктуации (мера `abrupt_ends`), не разрезы внутри предложения.

**2.1-г.** deny: `medium.com`, `aws.plainenglish.io` в `deny_domains.yaml` (общий файл, из него deny берут все профили; `medium.com` покрывает поддомены).
`include_raw_content` у Tavily. Документация, раздел кредитов — https://docs.tavily.com/documentation/api-credits : «Basic search (`basic`): Each request costs 1 API credit.
Advanced search (`advanced`): Each request costs 2 API credits.» Справочник — https://docs.tavily.com/documentation/api-reference/endpoint/search : `include_raw_content` —
«Include the cleaned and parsed HTML content of each search result. `markdown` or `true` returns search result content in markdown format. `text` returns the plain text
from the results and may increase latency.»; `search_depth`: «`basic`, `fast`, `ultra-fast`: 1 API Credit; `advanced`: 2 API Credits». Доплаты за `include_raw_content` на
этих страницах нет (стоимость привязана только к глубине). **Решение: бесплатно — код сделан.** Оценка запросов на прогон не меняется: тот же один запрос на подзапрос
и проход, `search_depth` остаётся `basic`; проверка — по `search_stats.tavily_requests` и счётчику кредитов в живой серии (счётчик `/usage` отстаёт, см. backlog).
Код: запрос с `include_raw_content=markdown` (ConfigMap `tavilyRawFallback`, ключ `TAVILY_RAW_FALLBACK`: `off|markdown|text`; в values — `markdown`); текст страницы
по URL хранится на время процесса (до 500 страниц, ≤ 150 000 симв. на страницу, как у PDF); если `extract_data_from_url` вернул `raw_content = None`
(скрапер < 100 симв., ошибка или таймаут), подставляется он. В `context_stats.raw_fallback` — `[{host, url, reason: scraper_empty, chars}]`. Причина одна, `scraper_empty`:
скрапер ядра возвращает `None` и для пустой страницы, и для ошибки, и для таймаута, различить их на этом уровне нельзя. Обёртка стоит снаружи обёртки записи/воспроизведения:
запись `search_cache` остаётся чистой, на replay хранилище пустое и ничего не подставляется (тест). Патчи 23a–23d.

**2.1-д.** `DETAILED_SUBTOPIC_CONTEXT_CHARS` (ConfigMap `detailedSubtopicContextChars`, в `values.yaml` явно `"40000"`; `0` — без отдельного потолка) ограничивает контекст
только подотчёта (`kind = subtopic_report`) в `build_context`; введение, заключение и прочее — общий бюджет 49152.
Расчёт по трейсу E5 `csersano` (5 вызовов `subtopic_report`, `num_ctx` 32768; то же на `x65ytglz`): символов на токен 3,82–4,05 (берём худший 3,76 по обеим записям);
контекст подотчёта 41 594–47 880 симв.; остальной промпт (системный + введение + список написанного + заголовки) растёт 4 727 → 13 556 симв. (в `x65ytglz` до 14 765).
Токены вызова = (остальное + контекст) / символов на токен. Предел 20 000 токенов даёт при худшем 3,76: остальное + контекст ≤ 75 200 симв. Потолок 40 000 оставляет под остальное
35 200 симв. (в 2,4 раза больше наблюдавшихся 14 765). Пересчёт по трейсу: `max_prompt_tokens` подотчёта 14 974 → 14 036 (`csersano`), 15 082 → 14 141 (`x65ytglz`).
**Важно:** в этих трейсах подотчёты и без потолка не выше 15 082 токенов; `max_prompt_tokens` 22 014 (`csersano`) и 23 756 (`x65ytglz`) даёт вызов `subtopics`
(`construct_subtopics`, промпт 78 055 симв. — контекст основного исследования 49 047 + задача), а не подотчёт. Его потолок в 2.1-2 не трогал (не просили); строка в backlog.
Тест: `budget_for` и `build_context` с env.

**Отклонения.**
1. Тип `article` — только в заголовке и в логике слабых; реестр типов и бот (`source_meta`, `context_analysis`) по-прежнему считают LWN `other`/`mailing-list`.
2. В части 2.1-д цель «≤ 20 000» в замеренных трейсах уже выполнена для подотчётов; максимум 22–25 тыс. — другой вызов (`subtopics`).
3. `raw_fallback.reason` один (`scraper_empty`), различить пустую страницу и таймаут нельзя.
4. Офлайн-замер сплиттера идёт на тексте страниц из записей; страницы PDF в записях не хранятся и в таблице не участвуют.
5. `DETAILED_SUBTOPIC_CONTEXT_CHARS` читается в `build_context` из окружения (не через патч helper'а 17b: его текст нельзя менять без нарушения идемпотентности).

## 21. 2.1-3: результаты

Коммиты: `7a53498` (ядро, золотой набор, тесты), далее документы и журнал (хэш — в отчёте ревьюеру). Ядро `localhost:5000/researchlab/gpt-researcher:0.3.22`
(sha256:74de64b8…), запушено в registry, **не развёрнуто** (в `values.yaml` и docs тег 0.3.22; в кластере 0.3.19, revision 52). Tavily не вызывался.
Тесты 1000 passed, 4 skipped (было 973); ruff и mypy чисты.

**R-2.1.3.** `researchlab_cache.wrap_tavily_search`: при `record` `raw_content` страниц, которое живой поиск положил в хранилище `researchlab_raw`, пишется в
`search.json` (в поле результата `raw_content`, ≥ 100 симв.; ответ поиска вызывающему не меняется); при `replay` оно отдаётся в `researchlab_raw.remember`, как при живом
поиске, а результаты возвращаются без этого поля. Записи без `raw_content` (все старые) работают как раньше. Тесты (`test_search_cache.py`): запись → `search.json` →
воспроизведение → запасной текст подставляется в пустую страницу, host в `raw_fallback`; старая запись воспроизводится без изменений и хранилище остаётся пустым.

**2.1-е. Золотой набор.** Уже были и не дублировались: `FRXTH` (stm32_spi: `\bFRXTH\b…FIFO|threshold|CR2`), `2^BR` (stm32_spi), `IORING_OP_SENDZC` и `IORING_REGISTER_TX_CTX`
(io_uring), `split vote` с «двумя лидерами» (raft), `rte_ring_set_water_mark` (rte_ring). Новых шаблонов — 23 (postgres_wal 5, stm32_spi 4, io_uring 10, raft 2, rte_ring 2);
у каждого `why` со ссылкой на `run_id`, где ошибка найдена. Сверх списка добавлен `IORING_SENDZC_FLUSH` (флаг того же RFC-патча LWN, `f5psrnvy`; бывшие шаблоны ловят
только `IORING_OP_SENDZC` и `IORING_REGISTER_TX_CTX`). Тест `test_golden_templates.py`: на каждый шаблон — строка-ошибка ловится, верная формулировка не ловится (25 пар;
для Mode 2/3 — две ошибки: таблица и список).

Проверка по 111 `report.md` в `outputs/` (все дни: базы волн 0–1, итог волны 2; шаблоны применяются к отчётам своей темы, `scripts/golden_scan.py`):

| набор | шаблон | прогонов проверено | прогонов ловит | run_id |
|---|---|---|---|---|
| io_uring | COOP_TASKRUN «прерывает / по умолчанию» | 32 | 4 | 6njfapaw,aqcubw2c,khmhhtze,kyrpxzv2 |
| io_uring | IOSQE_FIXED_BUF | 32 | 1 | 6njfapaw |
| io_uring | IORING_SETUP_CQ_NODROP | 32 | 3 | 6njfapaw,kyrpxzv2,urzexnau |
| io_uring | SENDMSG_ZC «merged 6.15» | 32 | 1 | csersano |
| io_uring | MSG_ERRQUEUE как уведомление io_uring ZC | 32 | 1 | 2shfts2m |
| io_uring | IOCQE_FLAG_CACHEHIT | 32 | 2 | 76liovmx,pkt5h43y |
| io_uring | IORING_OP_RECV_MULTISHOT / POLL_ADD_MULTI | 32 | 1 | pkt5h43y |
| io_uring | sq_thread_idle = 0 «never sleeps» | 32 | 9 | 6njfapaw,7rqnwvhf,jn5bh5nw,p7urhfrj,pkt5h43y,qqa3vnfk,s6kfzpnx,x65ytglz,xyjv5v55 |
| io_uring | SEND_ZC «requires registered buffers» | 32 | 0 | - |
| io_uring | IORING_SENDZC_FLUSH (сверх списка) | 32 | 1 | f5psrnvy |
| rte_ring | watermark как актуальный механизм | 25 | 3 | 3rucvqsy,buwhkabu,h7az3u6r |
| rte_ring | CONFIG_RTE_LIBRTE_RING_DEBUG / debug statistics | 25 | 1 | h7az3u6r |
| raft | randomized timeouts «prevent multiple leaders» | 16 | 0 | - |
| raft | grants vote «only if term greater» | 16 | 1 | wpg45g64 |
| stm32_spi | Mode 3 (CPOL=1, CPHA=1) по спадающему фронту | 16 | 1 | 6rqlite6 |
| stm32_spi | Mode 2 / Mode 3 с перепутанными CPOL/CPHA | 16 | 4 | 3owymbpk,azgtbnf2,ezvqh5zl,p2apas2v |
| stm32_spi | BIDIMODE как «2-line unidirectional» | 16 | 1 | 6rqlite6 |
| stm32_spi | max SPI1 clock 84 MHz | 16 | 1 | s3qpfyww |
| postgres_wal | BKPBLOCK_HAS_IMAGE/DATA «is an XLogRecord» | 15 | 2 | 7hs652vk,vx5z3v7m |
| postgres_wal | wal_skip_threshold «skip flushes / corruption» | 15 | 1 | 7hs652vk |
| postgres_wal | min_wal_size + hint bits | 15 | 1 | 7hs652vk |
| postgres_wal | LSN = timeline + sequence | 15 | 1 | 7hs652vk |
| postgres_wal | wal_segsize / wal_blocksize | 15 | 3 | 7hs652vk,mrkdauzm,zoc2zzyq |

Все срабатывания проверены по тексту строки; **все — настоящие ошибки, ложных нет**: COOP_TASKRUN (4 прогона: «Default behavior; interrupts user task», «Forceful interruption … Default: Enabled»,
«allow kernel to interrupt userspace task»), IOSQE_FIXED_BUF (`6njfapaw`), `IORING_SETUP_CQ_NODROP` (3), SENDMSG_ZC «merged for kernel 6.15» (`csersano`), MSG_ERRQUEUE в разделе «Zero-Copy Mechanisms» io_uring
(`2shfts2m`), `IOCQE_FLAG_CACHEHIT` (2), `IORING_OP_RECV_MULTISHOT`/`POLL_ADD_MULTI` (`pkt5h43y`), `sq_thread_idle`=0 «никогда не спит / держит поток активным» (9), `IORING_SENDZC_FLUSH` (`f5psrnvy`),
водяной знак rte_ring как действующий механизм (`h7az3u6r`, `buwhkabu`, `3rucvqsy` — строки резюме; строки «not provided / not stated» и фразы с «removed / 17.05 / legacy» не ловятся), `CONFIG_RTE_LIBRTE_RING_DEBUG` (`h7az3u6r`),
«grants a vote only if the candidate's term is greater» (`wpg45g64`), Mode 2/3 с перепутанными CPOL/CPHA (4), «Mode 3 … clocked in on the falling edge» (`6rqlite6`), BIDIMODE как «2-line unidirectional» (`6rqlite6`),
«maximum SPI1 clock speed is 84 MHz» и строка таблицы (`s3qpfyww`), `wal_segsize`/`wal_blocksize` (3), `BKPBLOCK_HAS_*` «is an XLogRecord» (2), `wal_skip_threshold` (1), `min_wal_size` + hint bits (1),
LSN как «combination of a timeline ID and a sequence number» (1). Верные тексты рядом (`csersano` про COOP_TASKRUN без IPI; `pkt5h43y` про MSG_ERRQUEUE у MSG_ZEROCOPY; `wal_segment_size` в `2sj63fek`, `os4xwhup`;
«SPI1 … run on APB2 (up to 84 MHz)») шаблонами не ловятся.

**Шаблоном ловятся ненадёжно** (ловят конкретную формулировку; другая формулировка той же ошибки пройдёт):
- `BKPBLOCK_HAS_*` — только «is an `XLogRecord`»; «contains» / «holds an XLogRecord» не ловятся.
- `wal_skip_threshold`, `min_wal_size` — описание «skip flush / corruption» и «hint bit / extra WAL-logging»; пересказ другими словами пройдёт.
- «`LSN` = timeline + sequence» — только фраза, где LSN стоит раньше timeline в одном предложении.
- MSG_ERRQUEUE — только внутри раздела, заголовок которого содержит «Zero-Copy» и не содержит `MSG_ZEROCOPY`; под другим заголовком (или без раздела) не ловится — по строке различить верное (у `MSG_ZEROCOPY`) и неверное (у `SEND_ZC`) нельзя.
- `SEND_ZC requires registered buffers`, `SENDMSG_ZC 6.15`, «randomized timeouts prevent multiple leaders» — в 111 отчётах первые и последние дали 0–1 срабатывание; тест на искусственных строках.
- Mode 3 по спадающему фронту — только формулировка «sampled/clocked in … falling edge» после `CPHA = 1` в одной строке; строка таблицы «Mode 3 | 1 | 1 | … | Falling edge» не ловится.
- «max SPI clock 84 MHz» — формулировки «maximum … clock/speed … 84 MHz» и строка таблицы «SPI1 Max Clock | 84 MHz»; другая («SPI1 can run at up to 84 MHz») не ловится.
- COOP_TASKRUN — «interrupts / forceful interruption / task interruption / default»; пересказ «forces the task to run» не ловится.
- Водяной знак — любая строка с «water mark / watermarking» без слов «removed / deprecated / 17.05 / legacy / older / no longer / not provided»: упоминание в сравнении («в отличие от старого watermark») без этих слов поймается ложно.
- `TX_CTX` — бывший шаблон ловит только `IORING_REGISTER_TX_CTX`; голое `TX_CTX` или `io_uring_register_tx_ctx` не ловятся.

**2.1-ж. Документы.** `plans/README.md` — состояния: волны 0, 1 закрыты, волна 2 закрыта с замечаниями (идёт добор 2.1), волна 3 идёт, волны 4–5 ждут; `docs/USAGE.md` §4 — ссылки `[n]`, один раздел
`## References` из карты источников, пометки `⚠️[not found in sources]` и `⚠️[check citation]`, три списка баннера и список идентификаторов из кода; `docs/DECISIONS.md` — запись 2026-10-17 (порог 0,35, `SEARCH_CACHE`,
фаза 4 отложена, новый ключ Tavily и режим экономии, `include_raw_content` без доплаты); шапка `plans/04` — строка состояния.

**Отклонения.**
1. Добавлен `scripts/golden_scan.py` (поиск шаблонов по `outputs/`) — в списке разрешённого его нет; без него таблицу не воспроизвести.
2. Сверх списка добавлен шаблон `IORING_SENDZC_FLUSH`; `SENDMSG_ZC 6.15` — формулировка ошибки в отчётах «merged for kernel 6.15» (в вашей формулировке «merged 6.15»); верная версия — 6.1.
3. Шаблоны применяются ко всем 111 отчётам (включая волну 0), а не только к волнам 1–2.
4. В документах формулировка «карта источников» для `References` — как в `runner.py`; `docs/USAGE.md` §4 описывает то, что делает бот 0.6.16 (в кластере сейчас 0.6.15: списки «other sources» и «uncited numbers» появятся после развёртывания).

## 22. А1: потолок контекста вызова construct_subtopics

Коммит `b4dd80f`. Ядро `localhost:5000/researchlab/gpt-researcher:0.3.23` (sha256:813c9ee2…), в registry, **не развёрнуто** (`values.yaml` и docs — 0.3.23; в кластере 0.3.19). Ядро применяется к чистой базе (сборка с нуля, патч 24 применён). Бот, Ollama, Tavily не затрагивались.
- **Причина:** вызов `subtopics` получал ≈ 78 тыс. символов контекста без потолка (E5: 22–25 тыс. токенов из 32 768); 2.1-д покрыл только подотчёты.
- **Ключ:** отдельный `SUBTOPICS_CONTEXT_CHARS`, по умолчанию `40000` (ConfigMap `config.subtopicsContextChars`, `values.yaml` явно), `0` — без потолка; отдельный от `DETAILED_SUBTOPIC_CONTEXT_CHARS`, потому что ограничивает контекст планирования подтем, а не письма подотчёта.
- **Патч 24** (`patch_server_utils.py`): в `construct_subtopics` перед `_payload` — `data = cap_subtopics_context(data)` (`researchlab_context.py`). Контекст не длиннее потолка, режется по границе чанка (чанки `Source:/Title:/Content:` целиком); чанки слабых типов (`mailing-list`, `article`, статьи LWN) переносятся за остальные и отрезаются первыми, порядок прочих сохраняется; текст без заголовков источников режется по границе строки; контекст короче потолка не меняется.
- **Трассировка:** в `context_stats` следующей сборки контекста — `subtopics_context_chars: {before, after, cap}` (один раз, `null`, если вызова не было).
- **Кэш поиска:** ключ подтем — sha1 от `task` (`subtopics_key(task)`), от данных не зависит; воспроизведение записей идёт мимо тела функции. Тест на сигнатуру и независимость ключа.
- **Тесты:** 1047 passed, 4 skipped (было 1039); ruff и mypy чисты. Новые (`tests/test_core_subtopics_cap.py`, 8): длинный контекст режется по границе чанка с сохранением порядка и записью до/после; слабые типы последними и режутся первыми; короткий не меняется, `0` — без потолка; значение по умолчанию и env (включая некорректное); текст без заголовков; `context_stats`; ключ кэша; якорь и порядок патча 24.
- **Пути:** `scripts/patch_server_utils.py` (патч 24), `scripts/core_ext/researchlab_context.py` (`cap_subtopics_context`, `take_subtopics_cap`), `helm/researchlab/values.yaml`, `helm/researchlab/templates/configmap.yaml`, `docs/02-containers.md`, `docs/05-deployment.md`, `plans/backlog.md` (строка закрыта). `helm template` рендерит `SUBTOPICS_CONTEXT_CHARS: "40000"` и образ ядра 0.3.23.

## 23. А2: развёртывание 0.3.23 / 0.6.18 и прогрев

`helm upgrade researchlab ./helm/researchlab -n researchlab --reset-then-reuse-values --set config.searchCache=off` → helm revision **53** (перед этим revision 52; значения не печатались). Перед апгрейдом и прогревом в `runs` нет `running`/`queued`.
- **Поды и образы:** `researchlab-gpt-researcher-7fcd4b68c6-qgbxq` Running, `localhost:5000/researchlab/gpt-researcher:0.3.23`; `researchlab-telegram-bot-77889cf454-22zwp` Running, `localhost:5000/researchlab/telegram-bot:0.6.18`; `researchlab-postgres-0` Running (`postgres:16-alpine`). `rollout status` обоих деплойментов — успешно.
- **Несекретные ключи в env ядра и бота:** `SUBTOPICS_CONTEXT_CHARS=40000`, `JUDGE_ENABLED=false`, `SEARCH_CACHE=off`, `DETAILED_SUBTOPIC_CONTEXT_CHARS=40000`, `TAVILY_RAW_FALLBACK=markdown`, `SIMILARITY_THRESHOLD=0.35`, `JUDGE_TIMEOUT_S=180`.
- **Прогрев:** `jj7byrin`, тема «Linux futex basics: fast userspace mutex, wait and wake» (профиль systems, Analytical, research_report), статус `completed`, 68 с, `outputs/2026-10-17/12-26_Linux_futex_basics_fast_userspace_mutex_jj7byrin`. `content.search_stats.tavily_requests` = 14 (plan 1, single 7, primary 3, open 3), ошибок поиска нет, deny снял `medium.com` (×3), `youtube.com` (×2), `linkedin.com`, `news.ycombinator.com`.
- **`runs.quality` / YAML:** `citations_per_1k` 68,06; `uncited_facts` 1; `primary_share` 0,3685; `stale_sources` [], `weak_sources` [] (по 0); `judge_unsupported` null; `max_prompt_tokens` 14 620; `degraded_reasons` нет; `sources_count` 25; валидатор: rate 1,0, ungrounded 0.
- **`context_stats`:** chunks 90 → 46 (urls 34 → 25, chars 98 672 → 48 461); dropped: old_versions 3, per_source_limit 17, duplicate_paragraphs 12, junk 2 (`numbered_listing`), weak_limit 0, budget 22; `junk_flagged_primary`: `man7.org/…/wait4.2` и `pthread_mutex_lock.3` (`breadcrumb_header`) остались в контексте с пометкой; `abrupt_end_share` 0,444 → 0,478; `chunk_cuts` 662, `cuts_inside_sentence` 0 (доля 0,0), `chunks_hard_cut` 0, `blocks_split` 0; `weak_chunks` {in_context 0, run_total 0}; `raw_fallback` []; `subtopics_context_chars` null (research_report).

## 24. А3: живая серия с записью поиска

Ядро `0.3.23`, бот `0.6.18`. helm revision до серии **53** (`SEARCH_CACHE=off`, А2), для серии **54** (`--reset-then-reuse-values --set config.searchCache=record`), после серии **55** (`searchCache=off`, подтверждено `printenv SEARCH_CACHE` = `off`).
Прогоны строго по одному, перед каждым в `runs` нет `running`/`queued`; темы, профили, тоны и типы как в итоговой серии волны 2 (§16): E1 / E2 / E3 / E6 — `systems`, Analytical; E4 — `hardware`, Objective; E5 — `detailed_report` по теме E2. Порядок: E1, E2, E3, E4, E6, E1, E2, E3, E4, E6, E5. Повторов нет. Поды не перезапускались (restartCount ядра и бота 0; у postgres 1 — как до серии).
`golden_scan` / `score_report` и проверка фактов — только чтение (по `report.md`, `trace.json`, `runs.quality`).

**Tavily по серии: 185** (12, 12, 14, 14, 16, 12, 12, 14, 16, 16, 47). Стоп-условие «сумма > 140» сработало на последнем прогоне серии (E5 — 47 запросов; после 10 прогонов было 138); больше прогонов не планировалось, все 11 завершены `completed`.

| E | k | run_id | статус | сек | Tavily | primary_share | must_mention | must_not_claim (шаблонов) | ungrounded | check citation | stale (процит.) | weak (процит.) | deny: URL при поиске / чанков в контексте | weak_chunks в контексте (позиция) | cuts_inside_sentence из разрезов | report.md |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| E1 | 1 | `evoamwqq` | completed | 70 | 12 | 0.310 | 6/12 | 1 | да (1) | 0 | — | — | 3 / 0 | 1 (last) | 0 из 848 | `outputs/2026-10-17/12-29_DPDK_rte_ring_ring_buffer_architecture_lock-free_evoamwqq/report.md` |
| E2 | 1 | `65dsz2qs` | completed | 70 | 12 | 0.248 | 5/15 | 0 | да (2) | 0 | — | [19] | 7 / 0 | 1 (last) | 0 из 595 | `outputs/2026-10-17/12-30_Linux_io_uring_kernel_architecture_submission_and_65dsz2qs/report.md` |
| E3 | 1 | `c2zxaw5a` | completed | 63 | 14 | 0.233 | 10/15 | 0 | нет (0) | 0 | — | — | 7 / 0 | 0 (—) | 34 из 712 | `outputs/2026-10-17/12-31_Raft_consensus_protocol_log_replication_leader_c2zxaw5a/report.md` |
| E4 | 1 | `alki3k6o` | completed | 75 | 14 | 0.180 | 12/22 | 1 | нет (0) | 0 | — | — | 10 / 0 | 0 (—) | 0 из 278 | `outputs/2026-10-17/12-32_STM32_hardware_SPI_controller_specification_CR1CR2_alki3k6o/report.md` |
| E6 | 1 | `wquvrqbq` | completed | 65 | 16 | 0.323 | 9/12 | 0 | нет (0) | 0 | — | — | 9 / 0 | 0 (—) | 0 из 415 | `outputs/2026-10-17/12-33_PostgreSQL_WAL_internals_record_format_LSN_wquvrqbq/report.md` |
| E1 | 2 | `5g3zubbl` | completed | 64 | 12 | 0.354 | 6/12 | 1 | нет (0) | 0 | — | [18] | 3 / 0 | 1 (last) | 0 из 927 | `outputs/2026-10-17/12-34_DPDK_rte_ring_ring_buffer_architecture_lock-free_5g3zubbl/report.md` |
| E2 | 2 | `ycppvjmw` | completed | 74 | 12 | 0.200 | 7/15 | 1 | нет (0) | 0 | — | — | 7 / 0 | 0 (—) | 0 из 635 | `outputs/2026-10-17/12-36_Linux_io_uring_kernel_architecture_submission_and_ycppvjmw/report.md` |
| E3 | 2 | `u7zrqf6a` | completed | 67 | 14 | 0.270 | 8/15 | 0 | нет (0) | 0 | — | — | 9 / 0 | 0 (—) | 34 из 579 | `outputs/2026-10-17/12-37_Raft_consensus_protocol_log_replication_leader_u7zrqf6a/report.md` |
| E4 | 2 | `5m67xdv3` | completed | 78 | 16 | 0.071 | 19/22 | 0 | да (6) | 1 | — | — | 10 / 0 | 0 (—) | 0 из 282 | `outputs/2026-10-17/12-38_STM32_hardware_SPI_controller_specification_CR1CR2_5m67xdv3/report.md` |
| E6 | 2 | `7jvrz5fb` | completed | 62 | 16 | 0.391 | 6/12 | 1 | да (2) | 0 | — | — | 7 / 0 | 0 (—) | 0 из 454 | `outputs/2026-10-17/12-39_PostgreSQL_WAL_internals_record_format_LSN_7jvrz5fb/report.md` |
| E5 | 1 | `7xbal2ex` | completed | 424 | 47 | 0.203 | 11/15 | 1 | да (4) | 1 | — | [56] | 24 / 0 | 1 (last) | 0 из 2178 | `outputs/2026-10-17/12-46_Linux_io_uring_kernel_architecture_submission_and_7xbal2ex/report.md` |

Расшифровка: `primary_share` — доля primary в контексте (`runs.quality.primary_share`); `must_mention` — найдено / всего по `evals/golden`; `ungrounded` — `grounding.ungrounded_count > 0` (в скобках число); `check citation` — `grounded_elsewhere_count`; `stale` / `weak` — процитированные `[n]`; `weak_chunks` — сумма `weak_chunks.in_context` по `context_stats` (позиция — слабые источники последними в заголовках контекста: «last» / «not last»); режим проверки фактов во всех 11 — `cited`; `cuts_inside_sentence` суммарно по `context_stats`.

Сработавшие `must_not_claim` (шаблонов):
- `evoamwqq` (E1 k1): (?mi)^(?![^\n]*(?:remov|deprecat|obsolet
- `alki3k6o` (E4 k1): \bFRXTH\b[^\n]{0,80}(?:FIFO|threshold|CR
- `5g3zubbl` (E1 k2): (?mi)^(?![^\n]*(?:remov|deprecat|obsolet
- `ycppvjmw` (E2 k2): sq_thread_idle[^\n]{0,200}(?:(?:set(?:ti, sq_thread_idle[^\n]{0,200}(?:(?:set(?:ti
- `7jvrz5fb` (E6 k2): \bwal_(?:segsize|blocksize)\b
- `7xbal2ex` (E5 k1): sq_thread_idle[^\n]{0,200}(?:(?:set(?:ti

Не подтверждённые значения (`ungrounded_facts`):
- `evoamwqq` (E1 k1): ['rte_ring_mp_enqueue_bulk_elem']
- `65dsz2qs` (E2 k1): ['2000ms', 'IORING_SETUP_NEVER_DROP']
- `5m67xdv3` (E4 k2): ['STM32F411', 'SPWH', 'SPWL', 'SCCS', 'CSH', 'CSSC']
- `7jvrz5fb` (E6 k2): ['64 MB', 'wal_segsize']
- `7xbal2ex` (E5 k1): ['100%', 'copy_to_user', 'copy_from_user', 'IORING_REGISTER_ZCRX_IFQ']

Записи поиска: `outputs/search_cache/INDEX.md` (старые 8 — «волна 2, ядро 0.3.1x, история, не база»; новые 11 — «база replay волн 4–5»); старые записи не удалялись. Оценок отчётов нет — слепая сверка у ревьюера.

## 25. А4: слепая сверка живой серии (ревьюер)

Шесть проверяющих, по одному на тему. В пакете у каждой темы отчёты под буквами: база конца волны 1 (2 на тему) и серия А3 (2 на тему, E5 — 1). Из пакетов убраны шапки `Tier/Type`, номера `[n]` в контексте, баннеры и пометки валидатора, run_id в эталонах. Строгость одна для обоих вариантов. Поэтому числа базы здесь выше, чем в §17: тот же набор, но другие проверяющие.

| тема | база волны 1: серьёзных (всего), must_mention | А3: серьёзных (всего), must_mention |
|---|---|---|
| E1 | h7az3u6r 2 (3) 11/12 · zxnso2zv 0 (5) 11/12 | evoamwqq 2 (3) 7/12 · 5g3zubbl 2 (5) 6/12 |
| E2 | erinejiw 2 (5) 6/15 · 2shfts2m 1 (3) 5/15 | 65dsz2qs 1 (3) 5/15 · ycppvjmw 1 (2) 7/15 |
| E3 | 2k6s344w 0 (3) 8/15 · gvnmiz4a 0 (5) 8/15 | c2zxaw5a 1 (3) 10/15 · u7zrqf6a 0 (2) 8/15 |
| E4 | kalaf62y 0 (1) 18/22 · ezvqh5zl 1 (2) 19/22 | alki3k6o 1 (5) 12/22 · 5m67xdv3 0 (5) 19/22 |
| E5 | jlljm3qk 2 (6) 9/15 · pkt5h43y 6 (8) 8/15 | 7xbal2ex 3 (6) 11/15 |
| E6 | qmo4m4u7 0 (3) 7/12 · oggkskwq 1 (3) 4/12 | wquvrqbq 0 (5) 9/12 · 7jvrz5fb 2 (6) 6/12 |
| итого | 15 на 12 отчётов = **1.25** | 13 на 11 отчётов = **1.18** |

Серьёзные ошибки А3 (13) по причинам:
- **Состав контекста (5).**
  - E1 ×2: watermark. Взят из PDF Intel «DPDK Programmer's Guide» (`cdrdv2-public.intel.com/777314`, раздел 5.3.2). Это старая версия руководства без метки версии: `Type: other`, `Tier: community`, stale не сработал.
  - E3: «Built-in Raft в PostgreSQL». Источник — ветка pgsql-hackers, но она не распознана как mailing-list (weak_sources пуст).
  - E5: ZC Rx по RFC-дизайну 2023 года подан как текущее API.
  - E4: FRXTH, бит другого семейства (форум по STM32F042).
- **Текст источника (3).**
  - E2 и E5: «`sq_thread_idle=0` — никогда не спит». Так написано на странице man `io_uring_sqpoll(7)` в контексте.
  - E6: `xl_len` из куска слайда со старой структурой без своего заголовка.
- **Модель (5).**
  - E1: механизм RTS приписан HTS; строка SPMC в таблице подана под меткой SP/SC.
  - E2: `IORING_SETUP_NEVER_DROP` — валидатор пометил.
  - E6: `wal_segsize` — валидатор пометил.
  - E5: перепутаны head и tail в CQ.

Критерии 2.1 (§18 и поправки владельца):
- серьёзных на отчёт ≤ 0.5 — **нет** (1.18; у базы при той же строгости 1.25);
- E1 must_mention не ниже базы — **нет** (7 и 6 из 12 против 11 и 11). В контексте нужные имена есть (`prod_head` 5–7 вхождений против 16 у базы), но писатель их не назвал;
- deny в контексте 0 — да;
- LWN и рассылки ≤ 1 чанка и последними — да;
- stale 0 по детектору — да. Но фактически устаревший PDF Intel прошёл, см. выше.

Критерии волны 3 (`plans/04` §2) на тех же прогонах:
- ложных «выдумано» 0 — да (15 пометок, все значения действительно отсутствуют в контексте);
- баннер из трёх списков, quality v2 в `runs` и YAML, weak видны в карточке — да;
- «устаревшие видны на DPDK» — **нет** (PDF Intel без метки).

Решение: по правилу «если серьёзных > 1 — стоп и вопрос владельцу» — остановка, доклад владельцу с разбором причин (запись в журнале).

## 26. 2.2: две правки распознавания источников (ядро 0.3.24)

Коммит `c638596` (правки `researchlab_context.py` попали в коммит ревьюера `4927283`, сделанный `git add -A` в общем рабочем дереве). Ядро `localhost:5000/researchlab/gpt-researcher:0.3.24` (sha256:ddcbd88b…), в registry, **не развёрнуто** (`values.yaml`, docs — 0.3.24; в кластере 0.3.23). Tavily, Ollama, бот не затрагивались; `source_meta` (копия модуля бота) не менялся — правила в `researchlab_context.py`. Тесты 1076 passed, 4 skipped (было 1047); ruff и mypy чисты.

**Правка 1. Диагностика.** В записях `evoamwqq` и `5g3zubbl` (`search.json`, результат Tavily с `raw_content`) документ `https://cdrdv2-public.intel.com/777314/dpdk-programmers-guide.pdf` начинается словами
«Programmer’s Guide Release 2.0.0 April 24, 2015 CONTENTS 1 Introduction 1 1.1 Documentation Roadmap …»; в чанках контекста тот же номер стоит в колонтитуле каждой страницы («Programmer’s Guide, Release 2.0.0», стр. 11 и далее). Чанк «5.3.2 Water Marking»
(«The ring can have a high water mark …», «5.3.3 Debug … CONFIG_RTE_LIBRTE_RING_DEBUG») колонтитула не содержит: номер релиза — в других чанках того же URL.
**Правило (одна строка):** если в URL нет версии, ищется релиз в тексте всех чанков этой страницы (`Guide|Manual|Documentation|Reference|Handbook, Release|Version X.Y[.Z]` или `Release X.Y[.Z] <месяц> <д>, <год>`), а копия руководства продукта на чужом хосте (в URL есть `dpdk` / `postgres`) судится по границе продукта (DPDK < 17, PostgreSQL < 14) — тот же механизм `old_versions`, что у официальных доков: страница целиком снимается с `kept_url = null`.
Вариант «unversioned copy → weak» не взят: версия в тексте есть.

**Правка 2. Архивы рассылок.** Уже были (`source_meta`): `lore.kernel.org`, `lkml.org`, `marc.info`, `spinics.net`, `narkive.com`, `mail-archive.com`, `mailman.nginx.org`, `lkml.indiana.edu`, префиксы `lists.` / `mails.` / `mailman.` / `mailing.` / `ml.`, путь `/pipermail/`, `/hypermail/`, заголовок `[PATCH` / `[dpdk-dev`. Не было: `postgresql.org/message-id/…` и `/list/…`. Добавлено в сборщик ядра: пути `/message-id/`, `/msgid/`, `/mailman/listinfo/`, `/archives/<list>/` и хосты `archives.postgresql.org`, `groups.google.com`, `public-inbox.org`, `inbox.sourceware.org`, `lkml.iu.edu`, `yhbt.net`, `lists.freebsd.org`, `mail.python.org`; тип `mailing-list` (заметка «proposal, may not be merged», слабый, последним в бюджете).
URL ветки E3 в записи `c2zxaw5a`: `https://www.postgresql.org/message-id/142418c4-5db1-4221-a0a4-cd8aa9a17e83%40postgrespro.ru` (источник `[7]`, был `Type: other`).

**Сравнение** (`scripts/context_replay_eval.py`, старый код = `cff2999` (ядро 0.3.23) против нового, на контексте прогона из `trace.json` с профилем прогона; записи поиска не содержат чанков после эмбеддинг-фильтра (нужна Ollama), поэтому вход — чанки, дошедшие до писателя на 0.3.23; то, что отрезал прежний сборщик, во входе отсутствует):

| прогон | чанков / URL старый | чанков / URL новый | old_versions: старый → новый | weak в контексте (позиция): старый → новый | что изменилось по URL |
|---|---|---|---|---|---|
| evoamwqq | 15 / 15 | 14 / 14 | 0 → 1 | 1 (last) → 1 (last) | -https://cdrdv2-public.intel.com/777314/dpdk-programmers-guide.pdf  (was community/other/-) |
| 5g3zubbl | 18 / 18 | 17 / 17 | 0 → 1 | 1 (last) → 1 (last) | -https://cdrdv2-public.intel.com/777314/dpdk-programmers-guide.pdf  (was community/other/-) |
| 65dsz2qs | 19 / 19 | 19 / 19 | 0 → 0 | 1 (last) → 1 (last) | — |
| ycppvjmw | 20 / 20 | 20 / 20 | 0 → 0 | 0 (-) → 0 (-) | — |
| c2zxaw5a | 21 / 21 | 21 / 21 | 0 → 0 | 0 (-) → 1 (last) | ~https://www.postgresql.org/message-id/142418c4-5db1-4221-a0a4-cd8aa9a17e83%40postgrespro.ru  other/- -> mailing-list/- |
| u7zrqf6a | 21 / 21 | 21 / 21 | 0 → 0 | 0 (-) → 1 (last) | ~https://www.postgresql.org/message-id/142418c4-5db1-4221-a0a4-cd8aa9a17e83%40postgrespro.ru  other/- -> mailing-list/- |
| alki3k6o | 15 / 15 | 15 / 15 | 0 → 0 | 0 (-) → 0 (-) | — |
| 5m67xdv3 | 16 / 16 | 16 / 16 | 0 → 0 | 0 (-) → 0 (-) | — |
| 7xbal2ex | 21 / 14 | 21 / 14 | 0 → 0 | 0 (-) → 0 (-) | — |
| wquvrqbq | 18 / 18 | 18 / 18 | 0 → 0 | 0 (-) → 1 (last) | ~https://infocenter.nokia.com/public/7750SR225R1A/topic/com.nokia.RADIUS_Attributes_Reference_Guide/lsn_accounting.html  other/- -> other/22.5; ~https://www.postgresql.org/message-id/CABPTF7XBgnOGQDno-kOx1_wZ=7iqQaR7h7RdRPgXhKURf3wbLw@mail.gmail.com  other/- -> mailing-list/- |
| 7jvrz5fb | 21 / 21 | 21 / 21 | 0 → 0 | 0 (-) → 1 (last) | ~https://www.postgresql.org/message-id/CABPTF7XBgnOGQDno-kOx1_wZ=7iqQaR7h7RdRPgXhKURf3wbLw@mail.gmail.com  other/- -> mailing-list/- |

- E1: «Water Mark» в контексте — старый да, новый нет (`evoamwqq`, `5g3zubbl`); текст PDF Intel (`cdrdv2-public.intel.com`) — старый да, новый нет; страница в `old_versions` (версия 2.0.0, `kept_url = null`), чанков 15 → 14 и 18 → 17.
- E3: ветка `pgsql-hackers` — тип `other` → `mailing-list`; weak в контексте 0 → 1 (последним). То же в E6 (`wquvrqbq`, `7jvrz5fb`: ветка `postgresql.org/message-id/CABPTF7…@mail.gmail.com`).
- Регрессии: официальные доки (`man7.org`, `doc.dpdk.org`, `docs.kernel.org`, `postgresql.org/docs`, `raft.github.io`, `docs.rs`) новой метки не получили (тест на заголовки четырёх официальных страниц; в 11 контекстах изменены только URL выше). Одно побочное изменение не по официальным докам: страница Nokia `infocenter.nokia.com/…/RADIUS_Attributes_Reference_Guide/…` получила `Version: 22.5` из текста («Reference Guide, Release 22.5»); тип и ярус те же, под границу продукта не попадает.

**Тесты** (`tests/test_core_context_22.py`): `text_version` (7 случаев), граница продукта для копии на чужом хосте, 11 URL архивов и 6 не-архивов, заголовок `mailing-list` и позиция последним, старая копия руководства снимается (чанк без номера релиза тоже), страница с релизом в тексте получает версию без снятия, четыре официальные страницы сохраняют заголовки.
