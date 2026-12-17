# PR 3. План реализации приглашений, восстановления и управления сеансами

> **Для исполнителей.** Использовать `superpowers:subagent-driven-development`. Выполнять задачи по порядку и отмечать завершённые шаги.

**Цель.** Сотрудник сам активирует запись и управляет сеансами. Восстановление требует проверки личности администратором.

**Архитектура.** Модуль access владеет подтверждениями и отзывом доступа. Модуль employees создаёт ожидающую запись и сообщает о блокировке через порт. Прикладные операции определяют транзакции, адаптеры отвечают за PostgreSQL, криптографию и доставку.

**Стек.** Python 3.15, FastAPI, SQLAlchemy, Alembic, PostgreSQL, JavaScript, pytest, Playwright.

**Основание.** [Проект решения, PR 3 и интеграция](../specs/2026-12-17-account-security-design.md). Зависит от контрактов PR 1 и PR 2.

## Общие ограничения

- Время передавать явно в UTC. При равенстве срока и текущего времени разрешение недействительно.
- Использовать отдельный PostgreSQL [по инструкции](../../04-development.md#42-тесты), имитацию доставки и настоящие одноразовые коды при управляемом времени. Запрещены реальные отправки и частичное включение на установке владельца.
- Каждая операция изменения доступа блокирует пользователя, проверяет действующие полномочия и состояние, записывает исполнителя, цель и результат без секретов. Ошибка аудита откатывает изменения. Режим «как сотрудник» исключает управление безопасностью.
- Новые маршруты ниже указаны относительно `/api/auth`. Для команд запретить неизвестные поля. Для ответов задать типизированные модели, скрыть хеши и секреты, кроме однократной очной выдачи. Не сохранять секреты в логах, кэше, аналитике.
- Цель — отдельно 100% строк и ветвей изменённого кода Python и JavaScript. Сохранить общие пороги.
- Все пути с префиксом `access/` и `employees/` отсчитываются от `app/modules/`. Коммиты, публикация и слияние после проверок согласованы. Фиксировать только проверенные файлы задачи. Миграции проверять на изолированных тестовых базах. Изменения базы владельца требуют отдельного подтверждения.

**Предложения для согласования до реализации.** Эти детали не заданы в проекте решения. Выбор остаётся за владельцем.

- Выдавать ссылки восстановления и подтверждения контакта на 15 минут с возможностью перевыпуска. Это ограничивает время злоупотребления, но при задержке почты потребуется новая ссылка. Срок приглашения остаётся 24 часа.
- Один универсальный бот с [Webhook](https://core.telegram.org/bots/api#getting-updates) вместо getUpdates. Проверять секрет X-Telegram-Bot-Api-Secret-Token до обработки тела. В одной транзакции исключать повтор обновления и направлять личные запросы привязки в access, события групп в notify. Проверить отказ для групповой активации, поддельного заголовка и повторной доставки. Каталог автоматически отражает добавление, переименование и выход бота без потери привязок. Личные контакты исключить из справочника. Описать переход и возврат, проверять только имитацией без регистрации реального Webhook.
- При двойной утрате рекомендую две отдельные ручные проверки личности с разными одноразовыми кодами администратора, по одной для сброса пароля и замены устройства. Связать оба решения с одной операцией, завершить её одной ссылкой после обоих подтверждений. Это потребует повторной проверки, зато одно разрешение не откроет второй сценарий.

## Особое внимание при проверке

1. Старый клиент прислал даже пустое поле пароля — явный отказ без записи.
2. Подтверждение старой заявки после замены контакта не меняет новый контакт.
3. Повторная выдача между показом ключа и подтверждением устройства прекращает регистрацию.
4. Два браузера одновременно открыли восстановление — завершить его можно один раз.
5. Два входа одновременно претендуют на последнее место — лимит сохраняется.

---

### Задача 1. Ожидающая запись и отказ от начальных паролей

**Файлы.** Создать `app/bootstrap/alembic/versions/0013_security_recovery.py`. Изменить `app/bootstrap/seed.py`, `app/bootstrap/stays_demo.py`, `app/core/identity.py`, `app/core/principal.py`, `app/core/passwords.py`, `app/core/security.py`, `app/bootstrap/registry.py`, `access/application/auth.py`, `employees/application/directory.py`, `employees/ports/store.py`, `employees/adapters/store.py`, `employees/interface/schemas.py`, `static/js/modules/employees.js`. Проверки — `tests/test_bootstrap_seed.py`, `tests/test_login_form.py`, `tests/test_schema_version.py`, `tests/test_employees_operations.py`, `tests/test_misc_hardening.py`, `e2e/employees.spec.mjs`, `e2e/screens-employees.spec.mjs`, `e2e/branches-operations-employees.spec.mjs`, `e2e/scenarios/layers.mjs`.

**Контракт.** `add_user(username: str, role: str, employee_id: int) -> None` создаёт `password_hash: str | None` со значением NULL. Ожидание активации отдельно от блокировки `is_active`. Действующие хеши сохраняются.

- [ ] Заменить ожидания выдачи пароля и добавить проверки создания и изменения карточки, новой базы и обновления с 0012.

```python
def test_pending_employee(employee_api):
    created = employee_api.create()
    assert "initial_password" not in created
    assert employee_api.can_login(created) is False
    for value in (None, "", "legacy"):
        assert employee_api.create_with(password=value).status_code == 422
        assert employee_api.edit(created, password=value).status_code == 422
        assert employee_api.unchanged(created)
```

- [ ] Реализовать в тестовом файле помощник `employee_api` поверх действующих маршрутов сотрудников и входа. Запустить `python -m pytest tests/test_employees_operations.py tests/test_misc_hardening.py tests/test_schema_version.py tests/test_bootstrap_seed.py tests/test_login_form.py -q`. Ожидать отказ проверки выдачи пароля.
- [ ] В единой ревизии `0013_security_recovery` от `0012_security_factor` разрешить NULL для хеша, добавить таблицы `security_contacts` (пользователь, канал, значение, версия, доказательство владения и утверждение), `security_grants` (цель, назначение, версия, хеш, сроки, состояния), `security_limits` (параметры задачи 5), поле `user_sessions.last_activity_at` с заполнением по created_at. Проверить сохранение существующих учёток и отсутствие автоматического подтверждения данных карточек.
- [ ] Убрать генератор, его подключение, поля формы, окно копирования и `initial_password`. В EmployeeIn отклонять сам ключ `password` с указанием на приглашение или восстановление. Для отсутствующего хеша использовать фиктивную проверку PR 2 и отказ, исключить NULL из истории PR 1.
- [ ] Проверить создание сотрудника из формы без отправки поля password. В начальном заполнении сохранить отдельную процедуру первого администратора PR 2, записи сотрудников без личного пароля создавать ожидающими, тестовые данные изолировать по правилам PR 2. В тестах проверить отказ при NULL через форму и программный вход, отсутствие допуска и рабочей cookie в обоих случаях.
- [ ] Повторить pytest и `CI=1 npx playwright test e2e/employees.spec.mjs e2e/screens-employees.spec.mjs e2e/branches-operations-employees.spec.mjs`. Ожидать успех без полей пароля.
- [ ] Зафиксировать изменения с сообщением «Создавать ожидающие учётные записи сотрудников без пароля».

### Задача 2. Подтверждение контактов и защищённая доставка

**Файлы.** Создать в `access/` файлы `domain/grants.py`, `ports/grants.py`, `adapters/grants.py`, `adapters/delivery.py`, `application/contacts.py`, `interface/recovery.py`, `interface/recovery_schemas.py` и `tests/test_security_contacts.py`. Изменить `access/manifest.py`, `app/core/config.py`, `app/bootstrap/registry.py`.

**Контракты.** `consume(digest: str, purpose: str, now: datetime) -> int` возвращает идентификатор пользователя после одноразового условного обновления. `send_email(address: str, link: str) -> None`, `send_telegram(chat_id: int, code: str) -> None` сообщают об ошибке через `DeliveryError`. PR 2 предоставляет `verify_admin_factor(db: Commit, principal: Principal, code: str, now: datetime) -> None` и `invalidate_pending(db: Commit, user_id: int) -> None` из `access/application/factors.py`.

- [ ] В новом файле тестов собрать фикстуру `contacts` с поддельными транспортами, проверить первую привязку, замену, попытку менеджера, отказ канала и откат аудита.

```python
def test_contact_version(contacts):
    old = contacts.request_email()
    contacts.replace_email()
    assert contacts.verify(old).status_code == 409
    assert not contacts.approved()
    assert not contacts.accept_chat(kind="group")
    assert not contacts.accept_chat(kind="private", already_owned=True)
```

- [ ] Запустить `python -m pytest tests/test_security_contacts.py -q`. Ожидать отсутствие маршрутов.
- [ ] Реализовать `POST /contacts/request`, `/contacts/verify-email`, `/contacts/approve`. Для чата принимать отдельную одноразовую заявку только через проверенный ответ бота из личного чата с числовым ID. Исключить служебные чаты, имена аккаунтов и чужие контакты, закрепить уникальность подтверждённого контакта в базе. Владение почтой не подтверждает чат. Для утверждения версии требовать ручную сверку личности и свежий код администратора.
- [ ] При замене аннулировать связанные разрешения и незавершённую привязку в той же транзакции. Данные карточки не использовать для обновления контактов. Владельцу без карточки оставить процедуру PR 2.
- [ ] Собрать ссылки из настроенного HTTPS-адреса приложения, игнорировать заголовок Host. Передавать токен во фрагменте ссылки, очищать фрагмент до сетевых запросов. Использовать защищённое соединение без записи сообщений в общий журнал. При отказе доставки аннулировать попытку, проверять отсутствие секретов в исключениях и журнале.
- [ ] Повторить pytest задачи, ожидать успешного прохождения.
- [ ] Зафиксировать изменения с сообщением «Подтверждать контакты отдельно от карточки сотрудника».

### Задача 3. Приглашение и привязка устройства

**Файлы.** Создать `access/application/invitations.py`, `tests/test_invitations.py`. Изменить `access/manifest.py`, `access/interface/recovery.py`, `access/interface/recovery_schemas.py`, `access/adapters/grants.py`, `access/application/factors.py`.

**Контракт.** `activate(db: Commit, token: str, code: str, password: str | None, now: datetime) -> str` использует `PasswordWriter.install(db: Commit, user_id: int, password: str, now: datetime) -> None` из PR 1 и `begin_enrollment(db: Commit, user_id: int, now: datetime) -> str` из PR 2. Результат — ограниченный допуск на пять минут в HttpOnly cookie `factor_challenge`.

- [ ] В `tests/test_invitations.py` создать фикстуру `invite` с управляемым временем. Проверить границы 24 часов и 15 минут, ранг, отсутствие права, блокировку, очную выдачу, параллельное погашение и сохранение совместимого пароля.

```python
def test_scanner_and_reissue(invite):
    invite.open_link_twice()
    assert invite.telegram_count == 0
    invite.send_code()
    assert invite.telegram_count == 1
    challenge = invite.activate()
    invite.reissue()
    assert not invite.confirm_factor(challenge)
    assert not invite.has_session()
```

- [ ] Запустить `python -m pytest tests/test_invitations.py -q`. Ожидать отсутствие выдачи.
- [ ] Зарегистрировать делегируемое `employees.invite`. В `POST /invitations` и `/invitations/revoke` проверять право и ранг цели. Для дистанционной выдачи требовать оба утверждённых контакта, для очной — проверку личности и разовый показ приглашения и кода без подтверждения контактов.
- [ ] Только явный `POST /invitations/send-code` с действующей ссылкой отправляет код в проверенный личный чат. Для очной выдачи отсчитать 15 минут с передачи. Отзыв и перевыпуск аннулируют ссылки, коды и pending через PR 2 под общей блокировкой пользователя.
- [ ] В `POST /invitations/activate` атомарно проверить и погасить оба доказательства, для новой записи требовать установку пароля, для существующей с совместимым паролем сохранить его и запретить подмену. Дальше использовать `POST /factor/setup` и `/factor/confirm` PR 2 с повторной проверкой действительности, затем новый вход.
- [ ] Повторить pytest задачи. Ожидать один успех при гонке, отсутствие рабочей сессии до полного входа.
- [ ] Зафиксировать изменения с сообщением «Проверять приглашение при активации сотрудника».

### Задача 4. Восстановление сотрудника

**Файлы.** Создать `access/application/recovery.py`, `tests/test_account_recovery.py`. Изменить `access/interface/recovery.py`, `access/interface/recovery_schemas.py`, `access/application/auth.py`, `access/adapters/grants.py`.

**Контракт.** `recover(db: Commit, token: str, password: str | None, now: datetime) -> str | None` определяет назначение по сохранённой заявке. Использует контракты задач 2–3, `AuthStore.revoke_all(user_id: int) -> None` и `revoke_factor(db: Commit, user_id: int) -> None` PR 2. Возвращает допуск к повторной привязке только при утрате устройства.

- [ ] В новом тесте реализовать фикстуру `recovery` с двумя независимыми подключениями к тестовой базе. Проверить недоступный канал, ложное подтверждение, повтор кода администратора, сбой аудита и оба варианта утраты.

```python
def test_single_reset(recovery):
    assert recovery.request("unknown") == recovery.request("known")
    assert sorted(recovery.race_password_reset()) == [200, 409]
    assert recovery.factor_unchanged()
    assert recovery.sessions() == recovery.active_links() == 0
```

- [ ] Запустить `python -m pytest tests/test_account_recovery.py -q`. Ожидать отсутствие восстановления.
- [ ] Для `POST /recovery/request` возвращать одинаковые статус 202 и тело независимо от существования, блокировки и каналов. В `POST /recovery/approve` проверить личность по отметке администратора, роль и его второй фактор. Передать одноразовую ссылку только на утверждённую почту или лично.
- [ ] Для `POST /recovery/complete` под блокировкой погасить ссылку, при смене пароля вызвать install с сохранением фактора, при потере устройства отозвать ключ и начать привязку. При двойной утрате требовать обе согласованные проверки до изменения данных. Отозвать старые допуски, ссылки и сеансы до выпуска нового допуска. Самостоятельная смена пароля также прекращает прежние сеансы и ссылки. Требовать нового входа.
- [ ] Повторить pytest задачи и `python -m pytest tests/test_user_sessions.py -q`. Ожидать успех и отсутствие частичных изменений.
- [ ] Зафиксировать изменения с сообщением «Разделить восстановление пароля и замену устройства».

### Задача 5. Ограничения, список сеансов и отзыв

**Файлы.** Создать `access/domain/limits.py`, `access/application/sessions.py`, `tests/test_security_limits.py`. Изменить `app/core/sessions.py`, `access/ports/auth.py`, `access/adapters/auth.py`, `access/application/auth.py`, `access/application/factors.py`, `access/application/invitations.py`, `access/interface/auth_routes.py`, `access/interface/schemas.py`, `employees/ports/store.py`, `employees/adapters/store.py`, `employees/application/directory.py`, `employees/application/lifecycle.py`, `app/bootstrap/registry.py`, `tests/test_dismiss_sessions.py`, `tests/test_user_sessions.py`.

**Контракт.** Расширить PR 2 до `AuthStore.issue(principal: Principal, *, verified_at: datetime, replace_session_id: int | None = None) -> str`. При лимите — `SessionLimitReached` со списком собственных сеансов и одноразовым допуском к выбору, ограниченным оставшимся сроком проверки PR 2. Порт сотрудников `block_access(user_id: int, employee_id: int) -> None` подключить при сборке.

- [ ] В `tests/test_security_limits.py` создать фикстуру `sessions` для двух конкурирующих входов. Покрыть чужой ID, отзыв текущего и остальных сеансов, блокировку в режиме подмены, границы счётчиков и отказ обычному пользователю в настройках.

```python
def test_session_limit(sessions):
    assert sessions.defaults() == (48, None, None)
    sessions.configure(devices=1, idle_minutes=5)
    assert sessions.parallel_logins().count("issued") == 1
    sessions.poll_for(minutes=5)
    assert sessions.active_count() == 0
```

- [ ] Запустить `python -m pytest tests/test_security_limits.py tests/test_dismiss_sessions.py tests/test_user_sessions.py -q`. Ожидать отказ проверки лимита.
- [ ] Добавить административные `GET` и `PUT /limits` для общего срока в часах, простоя в минутах, числа устройств и порогов попыток. Только положительные числа, NULL отключает лишь простой и предел устройств. Сохранить 48 часов по умолчанию и действующую настройку при обновлении. За пять минут разрешить 10 ошибок пароля на пару адреса и логина, 50 на адрес, 5 ошибок кода на пользователя и назначение. Повторная выдача не сбрасывает счётчик.
- [ ] Согласовать сроки обеих cookie и базы. Проверять оба срока на каждом запросе, обновлять активность только через `POST /sessions/activity` после действия пользователя. В `GET /sessions`, `DELETE /sessions/{id}`, `POST /sessions/revoke-others` ограничить выбор владельцем.
- [ ] После обоих факторов при исчерпании лимита вернуть выбор без рабочей сессии. В `POST /sessions/replace` перепроверить допуск и владельца выбранной записи, атомарно заменить её под блокировкой пользователя. При блокировке отозвать разрешения и все сеансы по user_id либо по совпадающему employee_id при impersonated.
- [ ] Повторить pytest задачи. Ожидать успех всех проверок.
- [ ] Зафиксировать изменения с сообщением «Ограничить и отзывать сеансы, включая вход от имени сотрудника».

### Задача 6. Интерфейс и проверка перехода

**Файлы.** Создать `static/js/modules/recovery.js`, `e2e/security-recovery.spec.mjs`. Изменить `static/index.html`, `static/js/app.js`, `static/js/core.js`, `static/js/modules/employees.js`, `static/js/modules/me.js`, `static/js/modules/settings.js`, `docs/openapi.json`, `docs/03-installation.md`, `docs/05-security.md`, `docs/07-manual.md`.

**Контракт.** `initRecovery(): void` подключает публичные действия перед входом. В профиле и настройках использовать маршруты задач 2–5. Завершение восстановления возвращает на форму входа.

- [ ] Написать браузерные сценарии обоих способов приглашения, контактов, потери пароля и устройства, выбора сеанса и отзыва в другой вкладке. Проверить отсутствие автоматической отправки.

```js
test('opening invitation requires explicit delivery', async ({ page }) => {
  const sends = [];
  page.on('request', req => {
    if (req.url().endsWith('/invitations/send-code')) sends.push(req.method());
  });
  await page.goto('/#invite=synthetic');
  expect(sends).toEqual([]);
  await page.getByRole('button', { name: 'Получить код' }).click();
  await expect.poll(() => sends).toEqual(['POST']);
});
```

- [ ] Запустить `CI=1 npx playwright test e2e/security-recovery.spec.mjs`. Ожидать отсутствие кнопки.
- [ ] Подключить экраны и действия по полномочиям. Для каждого кода использовать одно поле с вставкой и `autocomplete="one-time-code"`, для логина и паролей — `username`, `current-password`, `new-password`. Отслеживать действия пользователя отдельно от фоновых запросов. Повторить Playwright, ожидать успех.
- [ ] Описать переход старых клиентов, подготовку подтверждённых контактов, приглашений, ключей и доступа владельца к терминалу, недоступность каналов и восстановление. Сверить экспорт через `python tools/export_openapi.py`, `python tools/export_openapi.py --check`, `python tools/check_api_contract.py --verbose`, `python3 tools/doc_links.py`. Ожидать актуальный контракт и отсутствие ошибок ссылок.
- [ ] Выполнить `ruff check app tests`, `mypy app`, `npm run lint` и [проверки покрытия](../../04-development.md#покрытие-строк-и-ветвей). Зафиксировать по каждому языку результат и непокрытые ветви. Отдельно оставить владельцу проверку автозаполнения на macOS и iPhone и подключение личного устройства.
- [ ] Зафиксировать изменения с сообщением «Связать восстановление доступа и управление сеансами с интерфейсом». Не публиковать и не включать до проверки всех трёх этапов.
