# PR 1. План реализации политики паролей и передачи прав

> **Для исполнителей.** Использовать `superpowers:subagent-driven-development`. Выполнять задачи по порядку и отмечать завершённые шаги.

**Цель.** Администратор задаёт правила новых паролей, копирует или передаёт выбранные разрешения с предпросмотром и аудитом.

**Архитектура.** Чистые правила модуля access получают снимки данных и время. Прикладные операции используют порты хранения и общий `PasswordWriter` из ядра. Адаптеры работают в транзакции вызывающего сценария, реализации подключаются в реестре приложения.

**Стек.** Python 3.15, FastAPI, Pydantic, SQLAlchemy, PostgreSQL, Alembic, имеющийся argon2-cffi, JavaScript, lit-html, pytest и Playwright.

**Спецификация.** [Вход, приглашения и управление доступом](../specs/2026-12-17-account-security-design.md), разделы PR 1 и «Интеграция».

## Общие ограничения

- Только [отдельная тестовая база](../../04-development.md#42-тесты). Для миграции базы владельца нужно отдельное подтверждение. Не запускать частичную авторизацию у владельца.
- Пароль не менять, не обрезать и не записывать в журнал, адрес страницы, аудит, трассировку или файлы. Хранить только хеш Argon2id.
- Все даты — моменты UTC, время передавать явно. Новые команды записи строго типизированы, неизвестные поля запрещены.
- PR 2 проверяет срок после второго фактора. PR 3 использует общую установку при активации и восстановлении и закрывает старую выдачу пароля. До интеграции сохранить проверяемый вход.
- Покрытие изменённого кода — 100% строк и ветвей отдельно для Python и JavaScript. Не снижать пороги.
- Коммиты, публикация и слияние после проверок согласованы. Фиксировать только проверенные файлы задачи. Миграции проверять на изолированных тестовых базах. Изменения базы владельца требуют отдельного подтверждения.

## На что обратить внимание при проверке

1. Короткий старый пароль с пробелами сохраняет точное значение и допускает вход.
2. Пересчёт хеша при входе не продлевает срок и не сдвигает историю.
3. Личный запрет получателя может скрывать ещё один запрет группы.
4. Состав группы может измениться без изменения набора итоговых прав.
5. Вкладка, открытая до передачи, при следующем запросе теряет переданное право, сохраняя доступ по другим разрешениям.

---

### Задача 1. Правила и проверка до обновления

**Файлы.** Создать `app/modules/access/domain/passwords.py`, `tools/check_password_compatibility.py`, `tests/test_password_policy.py`. Изменить `app/core/passwords.py`, `docs/05-security.md`.

**Контракт.** В ядре определить неизменяемый `PasswordPolicy(min_length: int = 12, require_lower: bool = False, require_upper: bool = False, require_digit: bool = False, require_special: bool = False, history_count: int = 0, max_age_days: int | None = None)`. Домен экспортирует `validate_login(password: str) -> None`, `validate_new(password: str, policy: PasswordPolicy) -> None`, `is_expired(changed_at: datetime, now: datetime, policy: PasswordPolicy) -> bool`.

- [ ] Написать тесты с такими проверками. Для каждого обязательного класса проверить отсутствие и наличие, для пробела проверить, что он не заменяет знак пунктуации.

```python
def test_lengths_and_layout():
    policy = PasswordPolicy()
    assert validate_login(" a ") is None
    for n in (12, 128):
        assert validate_new(" " + "x" * (n - 2) + " ", policy) is None
    for n in (11, 129):
        with pytest.raises(Validation):
            validate_new("x" * n, policy)
    for invalid in ("я", "λ", "\n", "\x00"):
        with pytest.raises(Validation):
            validate_login(invalid)

def test_expiry_boundary():
    now = datetime(2026, 12, 17, tzinfo=UTC)
    assert not is_expired(now, now + timedelta(days=365), PasswordPolicy())
    assert is_expired(now, now + timedelta(days=1), PasswordPolicy(max_age_days=1))
```

- [ ] В `test_local_check` подменить скрытый ввод и проверить `assert main() == 0` для короткого допустимого пароля, `assert main() == 1` для кириллицы, `assert password not in out + err` в обоих случаях. Проверить отказ без интерактивного терминала.
- [ ] Запустить `python -m pytest tests/test_password_policy.py -q`. Ожидается ошибка импорта новых функций.
- [ ] Реализовать контракт. Для согласования в этом плане предложен точный алфавит U+0020–U+007E, то есть печатные символы ASCII с пробелом. Спецсимволы — `string.punctuation`. Нарушение алфавита даёт подсказку «Переключите раскладку на английскую». Длину и классы проверять только при установке. Срок истекает при достижении заданного числа полных суток.
- [ ] Реализовать `main() -> int` через `getpass`, без аргумента с паролем, базы и сети. Описать запуск `python -m tools.check_password_compatibility` из поставки обновления перед переключением версии. Команда проверяет алфавит, правильность пароля владелец подтверждает входом в прежнюю версию. Несовместимый пароль сменить в ней до перехода.
- [ ] Повторить тесты задачи. Ожидается успешное завершение.
- [ ] Зафиксировать изменения с сообщением «Описать правила паролей и локальную проверку совместимости».

### Задача 2. Хранение политики, истории и даты смены

**Файлы.** Создать `app/bootstrap/alembic/versions/0011_security_policy.py`, `app/modules/access/ports/passwords.py`, `app/modules/access/adapters/passwords.py`, `app/modules/access/application/passwords.py`, `tests/test_password_storage.py`. Изменить `app/core/identity.py`, `app/core/passwords.py`, `app/core/security.py`, `app/bootstrap/registry.py`, `tests/test_schema_version.py`.

**Контракт.** В существующий `PasswordWriter` добавить вызываемые поля с сигнатурами `install(db: Commit, user_id: int, password: str, now: datetime) -> None`, `expired(db: Commit, user_id: int, now: datetime) -> bool`, `validate_login(password: str) -> None`, `prepare(db: Commit, password: str) -> str` (хеш первой установки). Использовать `Commit` из `app/core/operation.py`. Сохранить `hash` для пересчёта хеша.

- [ ] Добавить `test_policy_upgrade_preserves_users(fresh_database)` на базе существующего сценария миграции и `test_history_and_age`. Проверки после перехода с `0010_job_failed_at` и установки двух разных паролей при глубине 1 следующие.

```python
assert migrated.password_hash == original_hash
assert before_upgrade <= migrated.password_changed_at <= after_upgrade
assert policy == PasswordPolicy()
assert not writer.expired(db, user_id, now)
with pytest.raises(Validation):
    writer.install(db, user_id, previous, now)
assert len(history) == 1
assert verify_password(previous, history[0].password_hash)
```

- [ ] В `test_install_rollback` прервать вызывающую транзакцию после установки, заново прочитать данные и проверить `assert (current_hash, changed_at, history) == before`. В `test_history_disabled` проверить `assert history == []` после смены при нулевой глубине.
- [ ] Запустить `python -m pytest tests/test_schema_version.py tests/test_password_storage.py -q`. Ожидается отсутствие новой ревизии или порта.
- [ ] Описать модели и ревизию `0011_security_policy` от `0010_job_failed_at`. Таблица `password_policy` содержит одну строку с ключом 1 и полями задачи 1. В `users.password_changed_at` типа `Moment` записать единый момент обновления для старых пользователей, для новых — время установки. В `password_history` хранить идентификатор, ссылку на пользователя, хеш и дату замены. Предусмотреть создание пустой базы и обратную схему без перезаписи текущих хешей. Описать потерю истории при понижении версии.
- [ ] Определить `PasswordStore` и `SqlPasswordStore` с методами `policy(*, lock: bool = False) -> PasswordPolicy`, `save(policy: PasswordPolicy) -> None`, `current(user_id: int, *, lock: bool) -> tuple[str | None, datetime]`, `history(user_id: int, count: int) -> list[str]`, `replace(user_id: int, password_hash: str, now: datetime, count: int) -> None`. Отсутствие текущего хеша допустимо для будущей первой активации. Не архивировать его.
- [ ] Реализовать функции контракта через фабрику хранилища и существующие `hash_password` и `verify_password`. При установке читать политику под общей блокировкой, затем блокировать пользователя на запись. При включённой истории сравнивать с текущим и N предыдущими хешами, сохранять последние N замен по порядку записи. При выключенной истории новых строк не создавать. Связать реализации в реестре без внутреннего `commit`.
- [ ] Повторить тесты задачи, включая `test_models_match_migrations` и `test_migrate_command_prepares_empty_base`. Ожидаются успешные проверки обеих схем.
- [ ] Зафиксировать изменения с сообщением «Сохранять политику и историю паролей в одной транзакции».

### Задача 3. Серверные точки установки и настройки

**Файлы.** Изменить `app/bootstrap/seed.py`, `app/bootstrap/stays_demo.py`, `app/bootstrap/registry.py`, `app/core/security.py`, `app/core/passwords.py`, `app/modules/employees/application/directory.py`, `app/modules/employees/ports/store.py`, `app/modules/employees/adapters/store.py`, `app/modules/access/application/auth.py`, `app/modules/access/application/passwords.py`, `app/modules/access/interface/auth_routes.py`, `app/modules/access/interface/access_api.py`, `app/modules/access/interface/schemas.py`, `app/modules/access/manifest.py`, `tests/test_access_operations.py`, `tests/test_password_storage.py`. Создать `tests/test_security_policy_api.py`.

**Контракт.** `GET` и `PUT /api/access/password-policy` возвращают `PasswordPolicyOut`. Для полной замены `PasswordPolicyIn` требует все поля задачи 1. Положительный минимум до 128, глубина от нуля, срок в положительных сутках или `null` для отключения. Максимум пароля всегда 128. Сценарии `read_policy(db: Commit, principal: Principal) -> PasswordPolicy` и `update_policy(db: Commit, principal: Principal, policy: PasswordPolicy) -> PasswordPolicy`.

- [ ] Написать `test_policy_access`, `test_legacy_login_and_rehash`, `test_all_password_writers`. Проверить форму и программный вход, обновление хеша со старыми параметрами, создание администратора, свою смену и оба режима карточки сотрудника. Для новых паролей из 11 символов ожидать отказ, из 12 — успех при исходных настройках.

```python
assert (admin_response.status_code, delegated.status_code, impersonated.status_code) == (200, 403, 403)
assert unknown_field.status_code == missing_field.status_code == invalid_limit.status_code == 422
assert login_with_short_original.status_code == 200
assert rehashed != original_hash
assert (changed_at, history) == before_rehash
assert generated_password not in audit_text
```

- [ ] Запустить `python -m pytest tests/test_security_policy_api.py tests/test_access_operations.py tests/test_password_storage.py -q`. Ожидаются 404 нового маршрута и принятие слишком короткого пароля.
- [ ] Добавить настройку только действующему администратору от своего имени с `access.manage`. Запись политики и аудит `password_policy_update` провести в одной транзакции. Для ошибок исключить возврат исходного содержимого секретных полей.
- [ ] Подключить `validate_login` к общей проверке входа и старого пароля, сохранить учёт неудач и прежнюю защиту от перебора. Обновление параметров хеша оставить вне `install`. Для смены вызвать `install` после проверки старого пароля под блокировкой пользователя (сначала взять общую блокировку политики, как в задаче 2). Запретить смену в режиме сотрудника. Сохранить отзыв сеансов. Проверку `expired` передать PR 2 в точке завершения второго фактора. Не выпускать PR 1 отдельно на рабочую установку.
- [ ] Для первого запуска применять `prepare`. В кадровом порте добавить `password_context() -> Commit`, адаптер возвращает текущий контекст операции. Заменить проверки фиксированного минимума и прямую запись хеша на `prepare` при создании и `install` при изменении. До PR 3 заменить `initial` на `initial(db: Commit) -> str` с криптографически случайной генерацией по действующим классам и длине. Убрать старое `minimum` после перехода всех потребителей. Тестовые и демонстрационные записи создавать по тем же правилам, секреты передавать при запуске, без фиксации значений в репозитории.
- [ ] Повторить тесты задачи и `python -m pytest tests/test_core_auth_branches.py tests/test_auth_disabled_branches.py tests/test_modules_architecture.py -q`. Ожидается успех, в том числе для старых учётных записей.
- [ ] Зафиксировать изменения с сообщением «Применять политику ко всем способам установки пароля».

### Задача 4. Расчёт копирования и передачи

**Файлы.** Создать `app/modules/access/domain/transfer.py`, `tests/test_rights_transfer.py`. Изменить `app/core/permissions.py`, `app/core/permission_catalog.py`. Создать `app/core/permission_rules.py` для общего чистого вычисления.

**Контракт.** `TransferRequest(source_id: int, recipient_id: int, action: Literal["copy", "transfer"], keys: tuple[str, ...])`. `preview(request: TransferRequest, snapshot: TransferSnapshot) -> TransferPreview`. Снимок содержит оператора и обоих участников с идентификаторами, именами, активностью, ролями, рангами, пределами назначения, базовыми правами, правками роли, составом групп, их решениями и личными правками. Результат содержит изменения личных прав обоих участников, происхождение и итог до и после, обязательные подтверждения и оставшиеся способы доступа.

- [ ] В `test_transfer_matrix` проверить обе операции для личного и унаследованного доступа, отсутствующего и уже имеющегося права получателя, смешанных запретов. В `test_alternative_access` проверить оставшийся просмотр шахматки.

```python
assert copied.source_after == snapshot.source.personal
assert transferred.source_after["stays.view"] == "deny"
assert "stays.view" not in personal_only.source_after
assert already_allowed.recipient_after == snapshot.recipient.personal
assert set(blocked.confirmations) == {"user:7:stays.view", "group:3:stays.view"}
assert "stays.occupancy" in transferred.remaining["board.read"]
```

- [ ] В `test_invalid_selection` проверить `with pytest.raises(Validation): preview(request, snapshot)` для пустого выбора, дублей, неизвестных, неэффективных, защищённых прав и `access.manage`.
- [ ] Запустить `python -m pytest tests/test_rights_transfer.py -q`. Ожидается ошибка импорта.
- [ ] Вынести вычисление `resolve(base: set[str], role: dict[str, str], groups: list[dict[str, str]], personal: dict[str, str], *, admin: bool) -> set[str]` в ядро. Сохранить порядок роли, групп с приоритетом запрета, личных решений и защищённых прав. Сверить с `effective_permissions`. Для альтернативных путей собрать наборы разрешений реальных действий по зависимостям `require_perm` и проверкам модулей, включая `app/modules/board/interface/views_api.py`. Проверить соответствие каталога действующим проверкам.
- [ ] Реализовать расчёт для выбранных ключей из `GRANTABLE_KEYS` за исключением `access.manage` и защищённых прав. При передаче убрать личное разрешение и повторно вычислить доступ. Добавлять личный запрет только при оставшемся наследовании. Для получателя без доступа сначала снять личный запрет в расчёте, затем добавить разрешение только при необходимости. Выделить каждый снимаемый или перекрываемый запрет роли, группы и пользователя как `scope:id-or-code:key`. Состав групп и все посторонние данные сохранить.
- [ ] Повторить тесты задачи и `python -m pytest tests/test_permissions_unification.py tests/test_access_rules.py -q`. Все проверки должны пройти.
- [ ] Зафиксировать изменения с сообщением «Рассчитывать действующие права и результат передачи».

### Задача 5. Проверка полномочий и атомарная запись

**Файлы.** Изменить `app/modules/access/ports/rights.py`, `app/modules/access/adapters/rights.py`, `app/modules/access/application/rights.py`, `app/modules/access/interface/access_api.py`, `app/modules/access/interface/schemas.py`, `app/modules/access/manifest.py`, `app/modules/employees/ports/store.py`, `app/modules/employees/adapters/store.py`, `app/modules/employees/application/directory.py`, `app/modules/employees/application/lifecycle.py`. Создать `app/core/access_lock.py`, `tests/test_transfer_operations.py`.

**Контракт.** `POST /api/access/transfers/preview` принимает поля `TransferRequest`, возвращает `TransferPreviewOut` с результатом задачи 4 и `revision: str`. `POST /api/access/transfers/apply` дополнительно требует `revision` и `confirmed: list[str]`, возвращает `Ok`. В прикладном слое `preview_transfer(db: Commit, principal: Principal, request: TransferRequest) -> tuple[TransferPreview, str]`, `apply_transfer(db: Commit, principal: Principal, request: TransferRequest, revision: str, confirmed: list[str]) -> None`.

- [ ] В `test_transfer_guards` охватить делегата, режим сотрудника, получателя-оператора, совпадение участников, неактивного получателя, превышение ранга каждого, отсутствие права у оператора, подмену выбора и частичное подтверждение. В `test_changed_membership` заменить группу равноценной после просмотра. В `test_double_transfer` использовать два соединения и общий момент старта. В `test_transfer_audit_rollback` вызвать исключение из `SqlRightsStore.audit` по образцу `tests/test_access_operations.py`.

```python
assert delegated.status_code == impersonated.status_code == rank_denied.status_code == 403
assert missing_confirmation.status_code == stale_membership.status_code == 409
assert sorted(statuses) == [200, 409]
assert (source_grants, recipient_grants, audit_rows) == before_failure
```

- [ ] Запустить `python -m pytest tests/test_transfer_operations.py -q`. Ожидается 404.
- [ ] Ввести `lock_access() -> None` в обоих портах. В адаптерах через общую функцию `lock_access(db: Session) -> None` блокировать строку встроенной роли администратора до конца транзакции через `SELECT ... FOR UPDATE`. Брать её первой во всех операциях записи прав, ролей, групп и членства, смены роли, отключения и восстановления сотрудника. После ожидания читать свежие значения, исключить повторное использование устаревших объектов сессии.
- [ ] Добавить `snapshot(operator_id: int, request: TransferRequest) -> TransferSnapshot` в `RightsStore`. Читать целостный снимок под той же блокировкой для обоих запросов. Проверить действующего администратора от своего имени, его `access.manage`, выбранные права и ограничения обоих рангов по `app/core/role_policy.py`. Исключить передачу себе, совпадение участников и неактивного получателя.
- [ ] Вычислять `revision` как SHA-256 канонического представления запроса и полного снимка без секретов. После проверки полномочий при изменении снимка вернуть 409 до повторного расчёта выбора. При совпадении заново вычислить результат, потребовать точное совпадение подтверждений без дублей. В одной `@atomic(rights_store)` операции применить только изменившиеся личные наборы через `replace_grants` и записать `access_copy` или `access_transfer` с оператором, участниками, ключами, подтверждениями и итогом. При отказе откатить обе записи.
- [ ] Повторить тесты задачи и `python -m pytest tests/test_access_rights_branches.py tests/test_access_operations.py tests/test_authz_matrix.py -q`. Ожидается один победитель при одновременной передаче и сохранение ручного управления.
- [ ] Зафиксировать изменения с сообщением «Применять подтверждённые права и записывать аудит в одной транзакции».

### Задача 6. Формы и проверка перехода

**Файлы.** Изменить `static/index.html`, `static/sw.js`, `static/js/app.js`, `static/js/modules/employees.js`, `static/js/modules/access.js`, `static/js/modules/settings.js`, `app/modules/access/manifest.py`, `docs/05-security.md`, `docs/07-manual.md`, `docs/openapi.json`. Создать `static/js/modules/settings_security.js`, `static/js/passwords.js`, `e2e/security-policy.spec.mjs`, `e2e/access-transfer.spec.mjs`.

**Контракт.** `validatePasswordInput(input: HTMLInputElement): boolean` проверяет алфавит. Настройки и предпросмотр используют ответы задач 3 и 5. Пароли внешних сервисов в настройки учётных записей не входят.

- [ ] В сценариях «Пароль при вставке и автозаполнении», «Изменение политики», «Передача после конфликта», «Доступ в открытой вкладке» проверить ввод, вставку, присвоение значения без события ввода с последующей отправкой, сохранение настроек, запрет при отсутствии подтверждения, обновление просмотра после 409 и следующий запрос из старого сеанса.

```js
await expect(password).toHaveValue(original);
await expect(page.getByText('Переключите раскладку на английскую')).toBeVisible();
await expect(applyButton).toBeDisabled();
expect(revokedResponse.status()).toBe(403);
expect(alternativeBoardResponse.status()).toBe(200);
```

- [ ] Запустить `CI=1 npx playwright test e2e/security-policy.spec.mjs e2e/access-transfer.spec.mjs`. Ожидается отсутствие экрана и команд.
- [ ] Подключить проверку полей логина, старого, нового и повторного пароля, включая временно сохранённые поля карточки. Проверять при вводе и перед отправкой, блокировать отправку ошибочного значения без подмены текста. Указать имена полей и `autocomplete` для `username`, `current-password`, `new-password`. Сохранить штатную отправку формы. Зарегистрировать новые модули и обновить список локальных ресурсов.
- [ ] Добавить экран «Настройки → Безопасность» через манифест и `registerModule`, скрыть вне собственного режима администратора. В «Права доступа → Пользователи» сохранить ручной редактор. Добавить выбор участников, действия и действующих ключей. Показать источники, сравнение до и после, оставшийся доступ, срок действия личного запрета до его снятия, отдельное подтверждение каждого исключения. При изменении выбора или конфликте сбросить подтверждения, получить новый просмотр без автоматической записи.
- [ ] Повторить браузерные проверки. Проверить отказ для действительно утраченного действия и доступность просмотра при `stays.occupancy`. Автозаполнение на macOS и iPhone оставить отдельной проверкой владельца.
- [ ] Описать переход, сохранение старых паролей, правила истории, срок, ограничения и примеры передачи. Обновить контракт командой `python tools/export_openapi.py`. Проверить `python tools/export_openapi.py --check`, `python tools/check_api_contract.py --verbose`, `python3 tools/doc_links.py` и ссылки на заголовки. Ожидается отсутствие расхождений.
- [ ] Выполнить `python -m ruff check .`, `python -m mypy` и [полные проверки покрытия](../../04-development.md#покрытие-строк-и-ветвей). Убедиться в прохождении порогов и проверить строки и ветви каждого затронутого участка. Зафиксировать пробелы и блокировать выпуск при незавершённой интеграции PR 2 и PR 3.
- [ ] Зафиксировать изменения с сообщением «Добавить настройки безопасности и предпросмотр передачи прав».
