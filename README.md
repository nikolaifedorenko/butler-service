# Батлер Сервис

Рабочее место батлерской службы отеля: учёт рабочего времени (График, Табель, банк часов,
переработки), шахматка гостей и броней, ночной отчёт, электрокары, документы и уведомления.
Расчёт времени ведёт детерминированный движок v7.1.

## Быстрый старт

Установите Docker с Compose v2. Для первой сборки нужен интернет и около 4 ГБ
свободного места. Подготовьте [ключ шифрования второго фактора](docs/03-installation.md#31-локальная-машина)
и разные пароли владельца и демо-сотрудников. Команды ниже рассчитаны на Bash.

```bash
cd butler-service
read -rs -p 'Ключ Fernet для второго фактора: ' FACTOR_ENCRYPTION_KEY
read -rs -p 'Пароль владельца (12–128 символов): ' ADMIN_PASSWORD
read -rs -p 'Другой пароль для демо-сотрудников: ' DEMO_PASSWORD
export FACTOR_ENCRYPTION_KEY ADMIN_PASSWORD DEMO_PASSWORD
docker compose up -d --build   # приложение, воркер, PostgreSQL и Gotenberg
docker compose ps
curl --fail --silent --show-error http://127.0.0.1:8000/api/health
```

Когда проверка вернёт HTTP 200 и `"ok":true`, при первом запуске
[получите аварийный ключ и код подключения](docs/03-installation.md#31-локальная-машина).
Откройте http://127.0.0.1:8000, войдите как `admin` с паролем из `ADMIN_PASSWORD`
и подключите устройство. В дальнейшем после пароля вводите код из приложения.
При первом запуске заполнение базы может занять несколько минут. При ошибке посмотрите `docker compose logs app` и
[раздел о запуске](docs/03-installation.md#31-локальная-машина).

## Документация

| Что нужно сделать | Куда идти |
|---|---|
| **Работаю в системе** | [Руководство](docs/07-manual.md) · [отметки](docs/07-manual.md#72-мои-отметки-сотрудник) · [шахматка](docs/07-manual.md#78-шахматка) · [семейное дерево](docs/07-manual.md#781-семейное-дерево) · [задачи](docs/07-manual.md#712-задачи) |
| **Настраиваю систему** | [Настройки](docs/07-manual.md#79-настройки) · [права доступа](docs/05-security.md#54-роли-права-группы) · [бланки заявлений](docs/08-document-templates.md) |
| **Разрабатываю и тестирую** | [Разработка](docs/04-development.md) · [архитектура](docs/02-architecture.md) · [интерфейс](docs/06-interface.md) · [AGENTS.md](AGENTS.md) |
| **Запускаю и обслуживаю** | [Установка](docs/03-installation.md) · [развёртывание](deploy/README.md) · [действия при сбоях](docs/10-operator-runbook.md#105-что-делать-при-сбоях) |

[Обзор продукта и роли](docs/01-overview.md) · [Спецификация расчёта v7.1](docs/09-timesheet-calculation-v7-1.md) · [Контракт API](docs/openapi.json) · [Архитектурные решения](docs/adr/) · [История изменений](CHANGELOG.md) · [Архив](docs/archive/README.md)

[Как сообщить об уязвимости](SECURITY.md) · [Сторонние компоненты и лицензии](NOTICE.md)

## Проверки

```bash
uv sync --locked && source .venv/bin/activate   # Python 3.15
python -m ruff check .
npm ci && npm run lint                          # Node.js 22 или новее
npx playwright install chromium
```

Используйте отдельную тестовую базу для pytest и Playwright. Команды запуска
PostgreSQL, браузерных сценариев и полной проверки с PDF приведены в
[руководстве разработчика](docs/04-development.md).
