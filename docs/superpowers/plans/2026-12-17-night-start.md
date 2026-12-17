# План реализации начала ведения ночных отчётов

> Для исполнителей обязателен superpowers:subagent-driven-development. Выполнять задачи по списку, независимые проверки вести параллельно.

**Цель** — исключить историю до первой смены, сохранить восстановление после простоя и очистить подтверждённую локальную выборку.

**Архитектура** — домен вычисляет дату, сценарий координирует операции, адаптер сериализует запись в существующей таблице settings. Один PR, без изменения схемы.

**Технологии** — Python 3.15, FastAPI, SQLAlchemy, PostgreSQL, JavaScript, Playwright.

**Проект** — [утверждённое решение](../specs/2026-12-17-night-start-design.md).

## Общие ограничения

Время объекта, дата YYYY-MM-DD. Существующие отчёты не удаляются при настройке. Только отдельная тестовая БД, один pytest за раз. Покрытие строк и ветвей Python и JS 100% без исключений. Все пути серверного модуля ниже относительно app/modules/night.

## Особое внимание при проверке

- Первый запуск в 08:00–11:59 не создаёт вчерашней смены.
- Одновременная инициализация с отсутствующим ключом не даёт дублей.
- Перенос даты вперёд сохраняет уже начатую смену.
- Права на справочники не открывают доступ к изменению даты.
- Ошибка сохранения и отмена переноса назад сохраняют прежнюю дату.

## 1. Границы и синхронизация

**Интерфейс** — domain/shift.py, initial_start_date(local: dt.datetime, earliest: dt.date | None) -> dt.date. В ports/reports.py и adapters/reports.py методы start_date() -> dt.date | None, lock_schedule() -> None, earliest_date() -> dt.date | None, save_start_date(day: dt.date) -> None.

- [ ] В tests/test_night_shift.py добавить test_initial_start_date с проверками для 1 января в 07:59, 08:00, 11:59, 19:59, 20:00 и установленной истории. В tests/test_night_write_concurrency.py добавить test_parallel_first_sync. Изолировать часы и дату в старых сценариях, восстанавливать состояние фикстур.

```python
assert initial_start_date(at_0759, None) == dt.date(2026, 12, 31)
assert initial_start_date(at_0800, None) == dt.date(2027, 1, 1)
assert initial_start_date(at_1159, earliest) == earliest
assert len(created_dates) == len(set(created_dates))
```

- [ ] Запустить .venv/bin/python -m pytest tests/test_night_shift.py tests/test_night_write_concurrency.py -q и подтвердить падение по новому требованию.
- [ ] Реализовать правило до 08:00 и с 08:00. В application/night.py внутри транзакции sync_reports взять общую транзакционную блокировку PostgreSQL через порт до первого чтения. Только при отсутствии ключа night_start_date сохранить минимум истории или вычисленную дату. Ограничить начало создания max(start_date, today - dt.timedelta(days=BACKFILL_DAYS)). Оставить проверку фактического начала в 20:00 и обработку закрытия всех смен независимо от даты.
- [ ] Проверить простой, рестарт, смену года, отсутствие создания в 19:59, одну запись в 20:00, автоматическое закрытие и ручное переоткрытие через .venv/bin/python -m pytest tests/test_night*.py tests/jobs/test_queue.py -q. Ожидается успех.
- [ ] Зафиксировать домен, порт, адаптер, синхронизацию и тесты отдельным коммитом.

## 2. Управление датой

**Интерфейс** — GET и PUT /api/night/start-date в interface/night_dicts_api.py, модель StartDate в interface/schemas.py с единственным обязательным полем start_date. В application/shift.py функции read_start_date(db: Commit, principal: Principal) -> dt.date и change_start_date(db: Commit, principal: Principal, day: dt.date) -> dt.date.

- [ ] В tests/test_night_dictionaries.py добавить test_start_date_access и test_start_date_validation. Проверить отказ для делегированной роли, пустого тела, null, пустой строки, лишних полей, даты со временем и 2026-02-30. Проверить запись старого и нового значения в аудит и независимость других настроек.

```python
assert denied.status_code == 403
assert invalid.status_code == 422
assert saved.json() == {"start_date": "2027-01-01"}
assert "01.01.2027" in pending.json()["note"]
```

- [ ] Запустить .venv/bin/python -m pytest tests/test_night_dictionaries.py -q, убедиться в отсутствии маршрута.
- [ ] Выполнить проверку администратора на сервере, исключить режим «как сотрудник». Запись и аудит под блокировкой задачи 1. В current_report вернуть существующий отчёт в первую очередь, иначе пояснить дату через TodayPendingOut.note без записи при чтении.
- [ ] Повторить тесты до успеха, обновить docs/openapi.json командой .venv/bin/python tools/export_openapi.py и проверить с --check. Запустить .venv/bin/python tools/check_api_contract.py --verbose.
- [ ] Зафиксировать API и тесты отдельным коммитом.

## 3. Интерфейс и документация

**Интерфейс** — static/js/modules/night_dict.js, renderNightDictScreen и отдельная форма даты перед вкладками. В static/js/modules/night.js использовать существующий вывод note. Задача независима от серверной реализации при подмене ответов в браузерных тестах.

- [ ] В e2e/night-dictionaries.spec.mjs и e2e/screens-night.spec.mjs добавить сценарии «Дата начала ночных смен» и «До начала учёта». Проверить права, обязательность даты, отмену, повтор после ошибок чтения и записи, защиту от двойного нажатия, обновление после открытия и сохранность справочников.

```js
await expect(page.getByLabel('Дата начала ночных отчётов')).toHaveValue('2027-01-01')
expect(writesAfterCancel).toBe(0)
await expect(page.getByText(/01\.01\.2027/)).toBeVisible()
```

- [ ] Запустить npx playwright test e2e/night-dictionaries.spec.mjs e2e/screens-night.spec.mjs на отдельном тестовом окружении и увидеть отсутствие формы.
- [ ] Реализовать загрузку и сохранение даты с подтверждением при переносе назад и пояснением окна восстановления. Не показывать форму при отсутствии полномочий. Обновить статику через python3 tools/bump_version.py.
- [ ] Повторить браузерные тесты до успеха. Обновить docs/07-manual.md и CHANGELOG.md, проверить python3 tools/doc_links.py. Зафиксировать изменения.

## 4. Выпуск и разовая операция

- [ ] Выполнить полный набор по [инструкции](../04-development.md), включая pytest, Playwright, Ruff, mypy, проверки архитектуры, JS и порогов покрытия. После ревью и успешного CI слить PR и проверить итоговый main.
- [ ] Проверить исправленную сборку с чистой тестовой БД, перезапуском и фоновым заданием. Локально остановить только app и worker, сверить проект, версию и том PostgreSQL. Применить отдельную транзакцию из утверждённого проекта вне исходников приложения.
- [ ] Заблокировать выбранные строки. Проверить 31 точную дату и 31 свободную секцию электрокаров без действий, отсутствие проверок, перехватов, материалов, ручного аудита, задач и notify_dispatches. При расхождениях откатить. Сохранить night_start_date=2026-12-17, удалить строго выбранные секции и отчёты, сверить количества и оставшиеся записи до фиксации.
- [ ] Запустить обновлённые app и worker. Проверить /api/health, дату начала, отсутствие старых отчётов после повторной синхронизации, сохранность остальных данных. Отчитаться о фактических количествах.
