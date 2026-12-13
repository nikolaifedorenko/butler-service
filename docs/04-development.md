# 4. Разработка и проверки

## 4.1 Окружение

* Python 3.15, менеджер зависимостей `uv` (`pyproject.toml` + `uv.lock`, с хешами пакетов).
* Node ≥ 22 — для ESLint и Playwright.
* Docker с Compose v2 — для PostgreSQL и сервиса PDF.

```bash
uv sync --locked                  # окружение из uv.lock, с dev-группой
source .venv/bin/activate
npm ci                           # ESLint, Playwright
npx playwright install chromium  # один раз
```

На чистом Linux для системных библиотек браузера используйте `npx playwright install --with-deps chromium`.

Для запуска приложения без контейнера поднимите локальную демо-базу.

```bash
docker compose up -d --wait db
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=54329 POSTGRES_USER=postgres POSTGRES_PASSWORD=dev \
POSTGRES_DB=postgres DEMO_SEED=1 \
python -m uvicorn app.main:app --port 8000
```

## 4.2 Тесты

Из корня репозитория поднимите PostgreSQL в отдельном проекте Compose.
Pytest и Playwright пересоздают используемые ими базы. В том же терминале задайте
`TEST_DATABASE_SERVER` с адресом тестового контейнера. Перед запуском сверьте порт,
особенно если рядом открыто демо-приложение. Для Playwright используйте `CI=1`.
В этом режиме Playwright запускает свои тестовые серверы и останавливается,
если порт занят. Для другого диапазона задайте `E2E_PORT`, например
`E2E_PORT=8280`: используются порты 8280, 8281 и 8282.
Успешная проверка завершается с кодом 0 и выводит число пройденных тестов.
Сводку пропусков проверьте отдельно.

```bash
DB_PORT=55429 docker compose -p butler-tests up -d --wait db
export TEST_DATABASE_SERVER=postgresql+psycopg2://postgres:dev@127.0.0.1:55429
python -m pytest tests/engine -q               # движок: приёмочные примеры EX-01…EX-55, инварианты
python -m pytest tests/ -q                     # весь набор, отдельная база на процесс pytest-xdist
python -m ruff check .                         # линтер Python
CI=1 npx playwright test
```

Для проверки реальной конвертации документов перед полным прогоном поднимите отдельный сервис
PDF. Ниже используется та же версия, что в CI. Демо- и боевой Compose используют свою
зафиксированную версию образа.

```bash
docker run --rm -d --name butler-test-pdf -p 127.0.0.1:55300:3000 gotenberg/gotenberg:9.5.1
curl --fail --silent --show-error --retry 20 --retry-all-errors --retry-delay 1 http://127.0.0.1:55300/health
GOTENBERG_URL=http://127.0.0.1:55300 python -m pytest tests/ -q
docker stop butler-test-pdf
```

PostgreSQL из предыдущего блока должен работать во время прогона с PDF. Без `GOTENBERG_URL`
проверки, которым нужна настоящая конвертация, пропускаются. После тестов остановите
тестовый PostgreSQL командой `DB_PORT=55429 docker compose -p butler-tests down`.

* Каталоги `tests/<модуль>/` повторяют модули; сквозные тесты лежат в корне `tests/`.
* Бюджет SQL-запросов: тесты `*_budget*` фиксируют число запросов на эндпоинт. Каждый запрос API
  читает сессию из базы — это один запрос в бюджете.
* Архитектурные законы: `tests/test_modules_architecture.py`, `tests/engine/test_architecture.py`
  и `lint-imports` (`.importlinter`). Число прямых `commit`, `HTTPException` и эндпоинтов без модели
  ответа по модулям фиксирует `tests/test_transactions.py` — оно может только уменьшаться.
### Покрытие строк и ветвей

После настройки тестовой базы выполните из корня репозитория:

```bash
python -m pytest tests/ -q --cov=app --cov-branch --cov-report=json:test-results/python-coverage.json
python tools/check_coverage.py test-results/python-coverage.json
CI=1 npm run e2e:coverage
python tools/check_coverage.py test-results/browser-coverage.json --browser
```

CI сохраняет отчёты `python-coverage` и `browser-coverage` в артефактах сборки.
Каждый порог проходит проверку по числу покрытых строк или ветвей.
Исходный замер сделан в полном [прогоне CI](https://github.com/nikolaifedorenko/butler-service/actions/runs/46269464043).

| Код | Исходный замер строк / ветвей | Минимум строк / ветвей |
|---|---:|---:|
| Python приложения | 94,86% / 84,57% | 100% / 100% |
| Домены модулей Python | 97,96% / 90,35% | 100% / 100% |
| Домен Табеля | 97,83% / 87,06% | 100% / 100% |
| JavaScript приложения | 82,80% / 66,97% | 100% / 100% |

Playwright использует временную копию статики с счётчиками Istanbul. В отчёт входят
все файлы JavaScript из `static/js/` и `static/sw.js`, включая файлы без выполненных строк.
Сторонние библиотеки из `static/vendor/` учитываются как внешние зависимости.
Локальный JSON-отчёт браузера сохраняется в `test-results/browser-coverage.json`.
Дополнительные аргументы после `npm run e2e:coverage --` передаются Playwright.
Выбор отдельных сценариев даёт покрытие только этого прогона.

## 4.3 Проверки интерфейса

| Команда | Что проверяет |
|---|---|
| `npm run lint` | ESLint: `no-undef`, неиспользуемое, запрет `innerHTML` / `insertAdjacentHTML` / `unsafeHTML` |
| `CI=1 npx playwright test` | сценарии в настоящем браузере (`e2e/`); три сервера на свежих демо-базах (`tools/e2e_server.sh`): основной, «сценарии» (длинные пути с изменением данных: настройки, фонд, норматив Табеля и Графика, «График = 4 слоя», шахматка под четырьмя ролями — `e2e/scenarios/`) и «ночной» (пояс подобран так, что идёт ночная смена: ночной обход, электрокары). Один проект: `--project=scenarios` |
| `CI=1 npx playwright test e2e/a11y.spec.mjs` | доступность: axe (WCAG 2.1 A и AA) по всем разделам и экранам «Настроек», светлая и тёмная тема (входит в `CI=1 npx playwright test`) |
| `CI=1 npm run screenshots` | снимки разделов под демо-ролями в `ui-screenshots/`. Использует тестовую базу Playwright из раздела 4.2. |
| `python tools/bump_version.py <версия> / --check` | версия статики в `index.html` и `sw.js` |
| `python tools/check_api_contract.py --verbose` | интерфейс не вызывает несуществующих маршрутов |

После любой правки JS или CSS перед коммитом нужно поднять версию (`bump_version.py 2026-11-19b`),
иначе CI падает на `--check`. Новый файл модуля добавляется в `static/index.html` и в список
оболочки `static/sw.js` — это делает тот же скрипт.

## 4.4 Контракты и документы

| Что | Как обновить | Проверка в CI |
|---|---|---|
| `docs/openapi.json` | `python tools/export_openapi.py` | `export_openapi.py --check` |
| лок-файл зависимостей | `uv lock` | `uv lock --check` |
| контракты import-linter | `python tools/gen_importlinter.py` | согласованность со списком модулей |
| ссылки в документах | — | `python tools/doc_links.py` (пути `app/…`, `docs/…`, относительные ссылки) |

Описания маршрутов в OpenAPI берутся из докстрингов. Правка докстринга роутера меняет
`openapi.json`.

`python tools/check_api_contract.py --verbose` сверяет пути, методы и имена параметров запроса
в литеральных вызовах браузера, включая `mutate(path, method, body)` в карточке задачи. Если метод
задаётся переменной, скрипт может проверить только наличие пути. Список операций без найденного
вызова полезен для проверки таких случаев вручную.

Фактические ответы сервера сверяются с OpenAPI в `tests/test_api_response_contracts.py`.
При добавлении проверки сравните статус и тип содержимого. Для файлов проверьте также имя и формат,
для ошибок — форму `detail`. В ответе 422 прикладное правило может вернуть строку, а проверка
полей возвращает список с путём `loc` и отклонённым значением `input`. У некоторых ограничений
есть дополнительное поле `ctx`, например минимальное значение ревизии задачи.

Для проверки формирования документов учитывайте разные коды отказа конвертера. У заявления
(`POST /api/docs/render`) об ошибке PDF сообщает 501, у ночного отчёта
(`GET /api/night/reports/{report_id}/export.pdf`) — 422. В обоих случаях клиент получает JSON
с описанием ошибки. Успешный запрос возвращает файл соответствующего типа.

Запускайте тесты на отдельном PostgreSQL, как описано в разделе 4.2.

## 4.5 CI

`.github/workflows/ci.yml`, четыре задания: Python (ruff, mypy всего `app/` без исключений, pytest с покрытием,
контракты, OpenAPI, самодиагностика схемы, `pip-audit`), JavaScript (синтаксис, `npm audit`,
ESLint, Playwright (обход разделов, сценарии)), сборка Docker-образа, gitleaks.

## 4.6 Правила кода

* История решений не пишется в комментарии и докстринги: она в git и ADR. Комментарий объясняет
  «почему» текущего кода.
* Правило слоёв — [документ 2](02-architecture.md), раздел 2.4–2.5; роутер не коммитит и не бросает
  `HTTPException`, операция прикладного слоя владеет транзакцией.
* Новый эндпоинт: модель запроса, модель ответа (`ApiModel`), право через `require_perm`.
* Разметка интерфейса — только шаблонами lit-html ([документ 6](06-interface.md)).
* Решение с последствиями — отдельный ADR в `docs/adr/`.

## 4.7 Как добавить

**Модуль.** Каталог `app/modules/<имя>/` со слоями и `manifest.py` (слой, меню, права, задачи);
`bootstrap/modules.py` находит манифест сам, правок в `main.py` и каталогах прав не нужно;
пересоберите контракты (`tools/gen_importlinter.py`).

**Экран интерфейса.** Файл `static/js/modules/<имя>.js` с `registerModule({ views: … })` или
`registerModule({ screens: … })` (экраны Настроек); подключение — `bump_version.py`; пункт меню и
право — в манифесте модуля на сервере.

**Фоновая задача.** `JobSpec` в манифесте модуля; обработчик — функция `(db, payload)`.
