# PR 2. Обязательный второй фактор — Implementation Plan

> **Для исполнителей.** Использовать `superpowers:subagent-driven-development`. Выполнять задачи по порядку и отмечать завершённые шаги.

**Цель.** Открывать рабочий сеанс только после пароля и одноразового кода, сохранить доступ владельца при переходе и потере устройства.

**Архитектура.** Модуль access ведёт один сценарий для формы и программного входа. Домен получает время явно, адаптеры шифруют ключи и атомарно погашают разрешения в PostgreSQL. Консоль владельца и приглашения PR 3 используют общий механизм привязки.

**Технологии.** Python 3.15, FastAPI, SQLAlchemy, Alembic, cryptography, PyOTP, qrcode, JavaScript, Playwright.

**Проект.** [Утверждённый проект, PR 2 и интеграция](../specs/2026-12-17-account-security-design.md)

## Общие ограничения

- Начинать от PR 1. Ревизию 0012 и зависимости вносит единый координатор после согласования. До PR 3 тестировать отдельно, переход владельца исключён.
- Только отдельный PostgreSQL из [инструкции](../../04-development.md#42-тесты). Все даты ниже — datetime UTC. Никаких реальных отправок, секретов в логах, файлах, адресах, кэше, аналитике и снимках тестов.
- Для каждой задачи сначала получить указанный отказ, после реализации повторить ту же команду до успеха. Коммиты, публикация и слияние после проверок согласованы. Фиксировать только проверенные файлы задачи. Миграции проверять на изолированных тестовых базах. Изменения базы владельца требуют отдельного подтверждения.
- В путях ниже `access/` обозначает `app/modules/access/`. Новые имена и маршруты ниже предложены для согласования до реализации.

## Особое внимание при проверке

1. Две вкладки подают один код одновременно. Только одна получает сеанс.
2. Пользователь повторяет ввод пароля. Счётчик ошибок второго шага сохраняется.
3. Привязка прервана и код выпущен заново. Старая вкладка больше не может закончить привязку.
4. Администратора понизили и снова повысили. Прежние резервные коды недействительны.
5. Аудит недоступен при аварийной замене. Прежние полномочия остаются целыми.

---

### Задача 1. Хранилище и локальные коды

**Файлы.** Создать `app/bootstrap/alembic/versions/0012_security_factor.py`, `access/domain/factors.py`, `access/ports/factors.py`, `access/adapters/factors.py`, `tests/test_factor_store.py`. Изменить `app/core/identity.py`, `app/core/config.py`, `app/bootstrap/registry.py`, `pyproject.toml`, `uv.lock`, `tests/conftest.py`.

**Интерфейсы.** После `0011_security_policy` добавить `UserSession.factor_verified_at: datetime | None`. Порт `FactorStore.consume_step(user_id: int, step: int) -> bool`, адаптер `FactorCrypto.match(secret: str, code: str, now: datetime) -> int | None` возвращает номер интервала.

- [ ] В `test_upgrade_and_replay` проверить новую БД и обновление с 0011, неизменные логин и хеш владельца, у старого сеанса `assert row.factor_verified_at is None`. Для независимых транзакций одного интервала проверить `assert sorted(results) == [False, True]`. В `test_crypto` проверить ведущий ноль, нецифры, границу 30 секунд, подмену шифротекста, отсутствие и неверный формат ключа.
- [ ] Запустить `python -m pytest tests/test_factor_store.py -q`. Сначала отсутствует FactorStore.
- [ ] Зафиксировать разрешённые версии через `uv add --bounds exact pyotp qrcode`, проверить `uv lock --check` и выполнить блок аудита pip-audit из `.github/workflows/ci.yml` в CI. Требуется успешная проверка разрешённых версий.
- [ ] В 0012 создать таблицы `user_factors` (пользователь, зашифрованный ключ, последний интервал), `factor_challenges` (хеш токена, пользователь, назначение, срок, зашифрованный кандидат), `factor_attempts` (пользователь, назначение, время), `factor_backup_codes` (пользователь, хеш), `owner_recovery` (единственный владелец, хеш, состояние первого подключения). Отразить в identity.py. Заполнять владельца только при однозначной проверке единственного администратора, для новой базы при создании администратора.
- [ ] В адаптере использовать Fernet из cryptography с отдельным `FACTOR_ENCRYPTION_KEY` вне БД, валидировать при сборке приложения, для тестов генерировать в памяти до импорта приложения. PyOTP проверяет ровно шесть ASCII-цифр текущего интервала. Погашение через условное обновление при `last_step IS NULL OR last_step < step`, успех только для одной изменённой строки.
- [ ] Повторить тесты задачи до PASS. Зафиксировать изменения с сообщением «Шифровать ключи и отклонять повторное использование кода».

### Задача 2. Первая привязка и передача управления из PR 3

**Файлы.** Создать `access/application/factors.py`, `app/bootstrap/owner.py`, `tests/test_factor_enrollment.py`. Изменить `app/bootstrap/seed.py`, порты и адаптеры задачи 1, `access/interface/auth_routes.py`, `access/interface/schemas.py`, `app/bootstrap/registry.py`.

**Интерфейсы.** В application/factors.py операции `begin_enrollment(db: Commit, user_id: int, now: datetime) -> str`, `invalidate_pending(db: Commit, user_id: int) -> None`, `revoke_factor(db: Commit, user_id: int) -> None` работают в транзакции вызывающего. Первая возвращает непрозрачный токен после подтверждения личности, последняя отзывает также резерв и незавершённые попытки. Для установки применять `PasswordWriter.install(db: Commit, user_id: int, password: str, now: datetime) -> None` из PR 1.

- [ ] В `test_owner_activation` проверить отказ вне интерактивного терминала, чужую роль, повторный выпуск после открытия QR, `assert old_confirm.status_code == 401`, границы 899/900 секунд, запрет после активации. В `test_enroll_employee` передать разрешение напрямую через begin_enrollment, проверить отзыв, `assert "backup_codes" not in body` и отсутствие сеанса после подтверждения.
- [ ] Запустить `python -m pytest tests/test_factor_enrollment.py tests/test_bootstrap_seed.py -q`. Сначала отсутствует begin_enrollment.
- [ ] Для новой демоустановки убрать общий пароль администратора, применить проверяемый PR 1 ввод владельца. В `python -m app.bootstrap.owner activate` проверять исходного единственного администратора под блокировкой, исключить уже подключавшегося, аннулировать прежний код и незавершённую привязку. Вывести случайный код однократно в терминал после успешной фиксации, хранить хеш на 15 минут.
- [ ] Под блокировкой пользователя реализовать операции порта и повторную проверку активности, роли, назначения и срока при каждом переходе. В POST `/api/auth/factor/activate` принять `{code: str}` только с подтверждением пароля (в тесте создать его через хранилище, в задаче 4 подключить вход), погасить код и выдать разрешение на привязку на 300 секунд в HttpOnly cookie `factor_challenge` с SameSite и Secure по правилам приложения. Для PR 3 устанавливать такую же cookie из результата begin_enrollment.
- [ ] POST `/api/auth/factor/setup` без тела возвращает `{manual_key: str, qr_svg: str}` локально через qrcode для одного кандидата. POST `/api/auth/factor/confirm` с `{code: str}` одной транзакцией погашает разрешение, записывает ключ и первый использованный интервал, фиксирует аудит. Ответ `{next: "login"}` для сотрудника. Для администратора сразу добавить выдачу через `rotate_backup_codes(db: Commit, user_id: int, now: datetime) -> list[str]` из application/factors.py, десять случайных кодов в поле backup_codes с хранением только хешей. Для всех ответов установить `Cache-Control: no-store`, исключить секреты из ошибок проверки и журналов.
- [ ] Повторить команду до PASS. Зафиксировать изменения с сообщением «Привязывать первое устройство по временному разрешению».

### Задача 3. Резерв и аварийный доступ

**Файлы.** Изменить файлы факторов задач 1–2, `app/bootstrap/owner.py`, `app/modules/employees/application/directory.py`, `app/modules/employees/ports/store.py`, `app/modules/employees/adapters/store.py`, `app/bootstrap/registry.py`, `access/interface/auth_routes.py`, `access/interface/schemas.py`. Создать `tests/test_factor_recovery.py`.

**Интерфейсы.** В application/factors.py добавить `verify_admin_factor(db: Commit, principal: Principal, code: str, now: datetime) -> None` в транзакции вызывающего для PR 3, `rotate_backup_codes(db: Commit, user_id: int, now: datetime) -> list[str]`. Использовать revoke_factor, invalidate_pending и PasswordWriter.install из задачи 2, `AuthStore.revoke_all(user_id: int) -> None`.

- [ ] В `test_backup_replacement` проверить `assert len(set(codes)) == 10`, единственный показ, пароль, повторный расход, продолжение через 299 секунд и отказ через 300, сохранение прежнего фактора до подтверждения. В `test_demote_promote` проверить `assert old_code_accepted is False` после повторного повышения. В `test_owner_emergency` проверить неверный ключ, второго администратора, сбой аудита (`assert snapshot_after == snapshot_before`), отзыв всех старых средств, повтор аварийного ключа.
- [ ] Запустить `python -m pytest tests/test_factor_recovery.py -q`. Сначала отсутствует rotate_backup_codes.
- [ ] Переиспользовать выдачу комплекта из задачи 2. POST `/api/auth/factor/backup/rotate` с `{code: str}` требует собственного сеанса и свежего TOTP через verify_admin_factor. Понижение в directory.py в той же транзакции аннулирует комплект и незавершённую замену, через контракт порта сотрудников и подключение в registry.py.
- [ ] POST `/api/auth/factor/backup` принимает `{code: str}` только после пароля администратора. Атомарно погасить код, разрешить исключительно setup и confirm на пять минут с продолжением после перезагрузки. При confirm заменить ключ, отозвать сеансы, незавершённые попытки и прежний комплект, выдать новый набор один раз.
- [ ] В консоли `python -m app.bootstrap.owner init-recovery` однократно при установке показать отдельный случайный ключ, оставить только хеш. Команда `python -m app.bootstrap.owner recover` со скрытым вводом ключа и нового пароля проверяет единственного владельца, применяет install, отзывает фактор, сеансы и разрешения, заменяет аварийный ключ, создаёт разовый допуск к повторной привязке по схеме задачи 2 и фиксирует аудит одной транзакцией. Показать новые данные только после фиксации. Обычная команда activate остаётся закрытой.
- [ ] Повторить команду до PASS. Зафиксировать изменения с сообщением «Восстанавливать доступ администратора с повторной привязкой устройства».

### Задача 4. Двухэтапный вход и сеансы

**Файлы.** Изменить `access/{application,ports,adapters}/auth.py`, файлы факторов и маршрутов задач 1–3, `app/core/sessions.py`, `app/core/auth.py`, `app/core/principal.py`, `tests/conftest.py`, `tests/test_login_form.py`, `tests/test_user_sessions.py`, `tests/test_session_and_headers.py`, `tests/test_security_hardening.py`, `tests/test_api_response_contracts.py`. Создать `tests/test_factor_login.py`.

**Интерфейсы.** В application/auth.py `login(db: Commit, ip: str, username: str, password: str, *, via_form: bool = False) -> tuple[str, str]` возвращает следующий шаг и закрытый токен. Порт `AuthStore.issue(principal: Principal, *, verified_at: datetime) -> str`. PR 1 предоставляет `validate_login(password: str) -> None` и `expired(db: Commit, user_id: int, now: datetime) -> bool` через PasswordWriter.

- [ ] В `test_two_steps` проверить оба входа, `assert me.status_code == 401` до второго шага и для старой cookie, запрет незарегистрированному сотруднику, истечение на 300-й секунде, смену состояния между этапами. В `test_parallel_login` проверить `assert sorted(statuses) == [200, 401]`. В `test_retry_after_password` проверить после пяти ошибок и нового пароля `assert response.status_code == 429`, независимость назначений и снятие ограничения через 300 секунд.
- [ ] Запустить `python -m pytest tests/test_factor_login.py tests/test_login_form.py tests/test_user_sessions.py -q`. Сначала прежний вход сразу даёт доступ к me.
- [ ] В login после validate_login и существующей проверки пароля сохранить лимиты 10 на адрес и логин, 50 на адрес за 300 секунд. POST `/api/auth/login` возвращает `{next: "verify" | "activate"}` и только factor_challenge на 300 секунд. POST `/api/auth/login-form` использует тот же сценарий и 303 на форму следующего шага без секретов в адресе. Сотрудника без привязки направлять к приглашению, без выдачи разрешения.
- [ ] Ввести для всех проверок кодов общий механизм из пяти ошибок за 300 секунд на пользователя и назначение, общий для процессов. Сериализовать проверку под блокировкой, фиксировать неудачу отдельно от отката деловой операции, пароль не очищает эти счётчики. Блокировать смешение назначений, неизвестные поля, пропуск, null и пустой код. Неверный или истёкший допуск даёт 401, запрещённое действие 403, лимит 429.
- [ ] POST `/api/auth/factor/verify` с `{code: str}` проверяет актуальное состояние, погашает шаг и допуск, вызывает expired, при успехе атомарно фиксирует аудит и issue, возвращает SessionOut и обе прежние cookie. Истёкший пароль даёт только `{next: "change_password"}` с ограниченным допуском к POST `/api/auth/factor/password` с `{new_password: str}`, после install отозвать сеансы и потребовать новый вход.
- [ ] В open_session требовать verified_at, в find_session отвергать NULL. При смене режима и пароля сохранять исходную дату проверки, исключить операции безопасности в режиме «как сотрудник». Проверить это в `test_impersonation_security` через `assert response.status_code == 403`.
- [ ] В tests/conftest.py подготовить тестовые привязки, генерировать настоящие коды на управляемом времени, продвигая его между входами. Через `rg -l '/api/auth/login|open_session\(' tests` сверить прямые вызовы, обновить каждый ожидающий полноценного входа и сохранить проверки ошибочных паролей.
- [ ] Обновить `docs/openapi.json` через `python tools/export_openapi.py`, повторить команду и `python -m pytest tests/ -q` до PASS. Зафиксировать изменения с сообщением «Требовать подтверждения второго фактора для каждого рабочего сеанса».

### Задача 5. Формы и проверка перехода

**Файлы.** Изменить `static/index.html`, `static/js/app.js`, `static/js/core.js`, `e2e/helpers.mjs`, `tools/e2e_server.sh`, `playwright.config.mjs`, `docs/openapi.json`, `docs/03-installation.md`, `docs/05-security.md`, `docs/07-manual.md`. Создать `e2e/factor.spec.mjs`, `tools/e2e_factors.py`.

**Интерфейсы.** Использовать ответы задач 2–4. Сохранить `login(page, username)` в e2e/helpers.mjs. Добавить GET `/api/auth/factor/status` в auth_routes.py и schemas.py, возвращающий только `{next: "verify" | "activate" | "setup" | "change_password"}` по действующему допуску, иначе 401.

- [ ] В `factor.spec.mjs` проверить форму, программный вход, вставку кода с нулём, обновление страницы при замене, две вкладки, устаревшую cookie, лимит и запрет повторного просмотра комплекта. Для поля проверить `await expect(page.locator('[autocomplete="one-time-code"]:visible')).toHaveCount(1)`.
- [ ] Запустить `CI=1 npm run e2e -- e2e/factor.spec.mjs --project=chromium`. Сначала поле отсутствует.
- [ ] При входе и перезагрузке читать status, отрисовывать соответствующую форму, показывать локальный QR и ручной ключ только на привязке. Имена и autocomplete для username, current-password, new-password и one-time-code, одно текстовое поле для кода с поддержкой вставки. Стирать секреты при уходе, исключить сохранение в хранилищах браузера. Загружать рабочие данные только после полного входа.
- [ ] Для всех трёх серверов Playwright подключить исключительно в тестовом процессе управляемые часы проверки факторов и отдельные ключи в памяти. Синхронизировать номер интервала с помощником через тестовую БД, получать реальный код через локальный процесс без журналирования. Исключить секреты из трассировок. Проверить прямые входы через `rg -l '/api/auth/login|#login-form' e2e`, перевести успешные на оба шага.
- [ ] Обновить контракт через `python tools/export_openapi.py`. Описать переход клиентов с SessionOut на обязательный второй шаг, резервирование ключа шифрования отдельно от БД, хранение аварийного ключа вне сервера и телефона, сверку пользователей, приглашений PR 3, пароля, терминала и восстановления до включения. Отдельно отметить проверку автозаполнения на macOS и iPhone владельцем после согласования перехода.
- [ ] Повторить браузерную проверку до PASS. Выполнить `python tools/export_openapi.py --check`, `python tools/check_api_contract.py --verbose`, `python3 tools/doc_links.py`, `python -m ruff check .`, `python -m mypy`, `npm run lint`. Все команды завершаются с кодом 0.
- [ ] Выполнить полный блок [проверки покрытия](../../04-development.md#покрытие-строк-и-ветвей) для Python и JavaScript. Проверить отдельно 100% строк и ветвей изменённого кода, зафиксировать пробелы и закрыть тестами без снижения порогов. Зафиксировать изменения с сообщением «Добавить привязку в браузере и описать переход на двухэтапный вход».
