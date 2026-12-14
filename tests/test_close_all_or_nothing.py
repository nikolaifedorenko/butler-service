"""Закрытие и пересчёт периода — «всё или ничего» по штату.

Сначала предпроверка всех, затем единая транзакция. При ошибке на любой стадии
результаты всего запуска откатываются. Выбрать сотрудников нельзя.

«Штат периода» в тестах — три своих сотрудника (подмена period_employees): тестовая база
общая на прогон, и сотрудники других тестов заблокировали бы закрытие.

Что проверяется:
  * один сотрудник с ошибкой — не закрыт никто, в ответе полный список;
  * после исправления закрываются все; уже закрытые пропускаются (докрытие);
  * пересчёт: у одного период не закрыт — не пересчитан никто;
  * employee_ids в запросе — 422;
  * индикатор настроек: «закрыт у N из M» со списком тех, у кого не закрыт.
"""
from __future__ import annotations

import calendar
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from queue import Queue
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, func, select

from app.core.time import local_date

TODAY = local_date()
PREV = (TODAY.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
DAYS = [dt.date(PREV.year, PREV.month, d).isoformat()
        for d in range(1, calendar.monthrange(PREV.year, PREV.month)[1] + 1)]
BODY = {"year": PREV.year, "month": PREV.month}
DATES_AT_RUN_TIME = ("TODAY", "PREV", "DAYS", "BODY")


def _hire(admin, name: str, tabel: bool) -> int:
    """Принят 1-го числа прошлого месяца, начальный банк посеян; tabel=False — Табель пуст."""
    r = admin.post("/api/employees", json={"full_name": name, "position": "Батлер",
                                           "hired_at": PREV.isoformat(), "schedule_group": "Смена 1"})
    assert r.status_code == 200, r.text
    eid = r.json()["id"]
    assert admin.post(f"/api/employees/{eid}/bank-adjust", json={
        "hours": 0, "date": PREV.isoformat(), "note": "посев", "reason_code": "OPENING_SEED"}).status_code == 200
    if tabel:
        _fill(admin, eid)
    return eid


def _fill(admin, eid: int) -> None:
    assert admin.post("/api/tabel/bulk", json={"employee_ids": [eid], "dates": DAYS,
                                               "code": "В"}).status_code == 200


@pytest.fixture
def staff(admin_client, db, monkeypatch):
    """Штат периода: Аккуратов и Порядков с Табелем, Пропусков — без Табеля."""
    from app.modules.people.application import Employee
    from app.modules.timesheet.application import mgmt_screen

    ids = {"ok1": _hire(admin_client, "Аккуратов Тест Закрытия", True),
           "ok2": _hire(admin_client, "Порядков Тест Закрытия", True),
           "bad": _hire(admin_client, "Пропусков Тест Закрытия", False)}

    def period_employees(session, first, last, only=None):
        return list(session.scalars(select(Employee).where(Employee.id.in_(ids.values()))
                                    .order_by(Employee.id)))

    monkeypatch.setattr(mgmt_screen, "period_employees", period_employees)
    yield ids
    for eid in ids.values():          # удалённые не попадают в штат следующих тестов
        admin_client.post(f"/api/employees/{eid}/delete")


def _closed(admin, eid: int) -> bool:
    r = admin.get("/api/mgmt", params={**BODY, "employee_id": eid})
    assert r.status_code == 200, r.text
    return r.json()["rows"][0]["state"]["closed"]


def test_cannot_apply_half_month_settings_to_closed_month(admin_client, staff, db):
    from app.modules.timesheet.adapters.orm import EngineSettingsVersion

    _fill(admin_client, staff["bad"])
    close = admin_client.post("/api/mgmt/close", json=BODY)
    assert close.is_success and close.json()["ok"], close.text

    payload = admin_client.get("/api/engine-settings").json()["active"]["payload"]
    payload["period_granularity"] = "half_month"
    publish = admin_client.put("/api/engine-settings", json={
        "valid_from": PREV.isoformat(), "payload": payload, "note": "Проверка закрытого месяца",
    })
    if publish.is_success:
        db.execute(delete(EngineSettingsVersion).where(EngineSettingsVersion.id == publish.json()["id"]))
        db.commit()

    assert publish.status_code == 422, publish.text
    assert "закрыт" in publish.json()["detail"].lower()


def test_old_period_configuration_cannot_hide_or_overwrite_closed_month(admin_client, staff, db):
    from app.modules.timesheet.adapters.orm import EngineSettingsVersion, PeriodClosing

    _fill(admin_client, staff["bad"])
    close = admin_client.post("/api/mgmt/close", json=BODY)
    assert close.is_success and close.json()["ok"], close.text
    payload = admin_client.get("/api/engine-settings").json()["active"]["payload"]
    payload["period_granularity"] = "half_month"
    version = EngineSettingsVersion(valid_from=PREV, payload=payload, note="Прежняя несовместимая настройка")
    db.add(version)
    db.commit()

    try:
        table = admin_client.get("/api/mgmt", params={**BODY, "half": 2})
        assert table.is_success, table.text
        data = table.json()
        assert data["granularity"] == "month" and data["half"] is None
        assert data["days"] == DAYS
        assert {row["source"] for row in data["rows"]} == {"saved"}

        export = admin_client.get("/api/mgmt/xlsx", params={**BODY, "half": 2})
        assert export.is_success, export.text
        with closing(load_workbook(BytesIO(export.content), read_only=True)) as book:
            assert next(book.active.values)[2:2 + len(DAYS)] == tuple(day[-2:] for day in DAYS)

        refused = admin_client.post("/api/mgmt/recalculate", json={**BODY, "half": 1})
        assert refused.status_code == 409, refused.text
        rows = db.scalars(select(PeriodClosing).where(PeriodClosing.employee_id.in_(staff.values()))).all()
        assert len(rows) == len(staff)
        assert {row.revision for row in rows} == {1}
        assert {row.period_end.isoformat() for row in rows} == {DAYS[-1]}

        # Частичное закрытие встречалось в прежних версиях. Остаток штата
        # нельзя рассчитывать по несовместимому режиму рядом со снимками месяца.
        db.delete(rows[-1])
        db.commit()
        partial = admin_client.get("/api/mgmt", params=BODY)
        assert partial.is_success, partial.text
        partial_rows = partial.json()["rows"]
        assert sum(row["source"] == "saved" for row in partial_rows) == len(staff) - 1
        error, = [row["error"] for row in partial_rows if row["error"]]
        assert "Проверьте настройки расчётного периода" in error
    finally:
        db.delete(version)
        db.commit()


def test_direct_read_and_recalculate_require_saved_period_end(admin_client, staff, db):
    from app.modules.timesheet.application.engine_common import now_utc
    from app.modules.timesheet.application.errors import PeriodConfigurationMismatchError
    from app.modules.timesheet.application.months import half_month_period
    from app.modules.timesheet.application.recalculate import recalculate
    from app.modules.timesheet.application.view_period import view_period
    from app.modules.timesheet.composition import engine_ports

    _fill(admin_client, staff["bad"])
    close = admin_client.post("/api/mgmt/close", json=BODY)
    assert close.is_success and close.json()["ok"], close.text
    now = now_utc()
    eid = staff["ok1"]

    for operation in (view_period, recalculate):
        with pytest.raises(PeriodConfigurationMismatchError):
            operation(str(eid), half_month_period(PREV.year, PREV.month, 1), now, engine_ports(db, None, now))

    rows = admin_client.get("/api/mgmt", params={**BODY, "employee_id": eid}).json()["rows"]
    row = next(row for row in rows if row["employee"]["id"] == eid)
    assert row["revision"] == 1
    assert row["effective_period"]["end"] == DAYS[-1]


def test_publish_checks_bounds_after_concurrent_close_commits(admin_client, staff, app_stack, db, monkeypatch):
    from app.modules.timesheet.adapters.sql_closings import SqlSettlementStore
    from app.modules.timesheet.application import engine_settings
    from tests.conftest import _login

    _fill(admin_client, staff["bad"])
    other = _login(app_stack["app"], "admin")
    payload = other.get("/api/engine-settings").json()["active"]["payload"]
    payload["period_granularity"] = "half_month"
    ready = Event()
    release = Event()
    backend: Queue[int] = Queue()
    save_result = SqlSettlementStore.save_result
    lock_period_settings = engine_settings.lock_period_settings

    def wait_before_save(store, *args, **kwargs):
        ready.set()
        assert release.wait(timeout=15)
        return save_result(store, *args, **kwargs)

    def trace_publish_lock(session, *, exclusive):
        backend.put(session.scalar(select(func.pg_backend_pid())))
        return lock_period_settings(session, exclusive=exclusive)

    monkeypatch.setattr(SqlSettlementStore, "save_result", wait_before_save)
    monkeypatch.setattr(engine_settings, "lock_period_settings", trace_publish_lock)
    with ThreadPoolExecutor(max_workers=2) as pool:
        closing_request = pool.submit(admin_client.post, "/api/mgmt/close", json=BODY)
        try:
            assert ready.wait(timeout=10)
            publishing_request = pool.submit(other.put, "/api/engine-settings", json={
                "valid_from": PREV.isoformat(), "payload": payload, "note": "Настройки в момент закрытия",
            })
            pid = backend.get(timeout=10)
            deadline = monotonic() + 5
            while not db.scalar(select(func.pg_blocking_pids(pid))):
                assert monotonic() < deadline, "Публикация не ждёт транзакцию закрытия"
                sleep(0.02)
        finally:
            release.set()
        close = closing_request.result(timeout=20)
        publish = publishing_request.result(timeout=20)

    assert close.is_success and close.json()["ok"], close.text
    assert publish.status_code == 422 and "закрыт" in publish.json()["detail"].lower(), publish.text


def test_one_error_blocks_everyone(admin_client, staff):
    r = admin_client.post("/api/mgmt/close", json=BODY)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] is False and out["stage"] == "check" and out["done"] == []
    assert [e["employee_id"] for e in out["errors"]] == [staff["bad"]]
    assert "Пропусков" in out["errors"][0]["name"] and out["errors"][0]["error"]
    assert not _closed(admin_client, staff["ok1"]) and not _closed(admin_client, staff["ok2"])

    _fill(admin_client, staff["bad"])                       # исправили — закрываются все
    out = admin_client.post("/api/mgmt/close", json=BODY).json()
    assert out["ok"] is True and out["stage"] == "save" and out["errors"] == []
    assert sorted(d["employee_id"] for d in out["done"]) == sorted(staff.values())
    assert all(_closed(admin_client, eid) for eid in staff.values())

    again = admin_client.post("/api/mgmt/close", json=BODY).json()  # закрыт у всех
    assert again["ok"] is True and again["done"] == [] and again["skipped_closed"] == 3


def test_partially_closed_period_is_completed(admin_client, staff):
    """Период, закрытый частично (прежние правила, сбой посреди закрытия): «Закрыть»
    докрывает оставшихся, уже закрытых пропускает."""
    from tests.period_ops import period_action

    assert period_action("close", staff["ok1"], PREV.year, PREV.month)["errors"] == []
    _fill(admin_client, staff["bad"])
    out = admin_client.post("/api/mgmt/close", json=BODY).json()
    assert out["ok"] is True and out["skipped_closed"] == 1
    assert sorted(d["employee_id"] for d in out["done"]) == sorted([staff["ok2"], staff["bad"]])


def test_recalculate_all_or_nothing(admin_client, staff):
    from tests.period_ops import period_action

    for key in ("ok1", "ok2"):
        assert period_action("close", staff[key], PREV.year, PREV.month)["errors"] == []
    out = admin_client.post("/api/mgmt/recalculate", json=BODY).json()
    assert out["ok"] is False and out["done"] == []
    assert [e["employee_id"] for e in out["errors"]] == [staff["bad"]]
    revisions = admin_client.get("/api/mgmt", params={**BODY, "employee_id": staff["ok1"]}).json()
    assert revisions["rows"][0]["revision"] == 1               # пересчёта не было


@pytest.mark.parametrize("kind", ["close", "recalculate"])
def test_write_failure_rolls_back_entire_staff(admin_client, staff, db, monkeypatch, kind):
    from app.core.audit import AuditLog
    from app.modules.timesheet.adapters.orm import PeriodClosing
    from app.modules.timesheet.adapters.sql_closings import SqlSettlementStore
    from tests.period_ops import period_action

    _fill(admin_client, staff["bad"])
    ids = list(staff.values())
    if kind == "recalculate":
        for eid in ids:
            assert period_action("close", eid, PREV.year, PREV.month)["errors"] == []

    closing_rows = select(PeriodClosing.employee_id, PeriodClosing.revision, PeriodClosing.result,
                          PeriodClosing.flags, PeriodClosing.closing_bank_minutes, PeriodClosing.deferred_in
                          ).where(PeriodClosing.period_start == PREV, PeriodClosing.employee_id.in_(ids)
                                  ).order_by(PeriodClosing.employee_id)
    action = "period_close" if kind == "close" else "period_recalculate"
    person_audits = select(AuditLog.id).where(AuditLog.action == action,
                                             AuditLog.target.in_([f"employee:{eid}" for eid in ids]))
    before = db.execute(closing_rows).all()
    audits_before = set(db.scalars(person_audits))
    real_save = SqlSettlementStore.save_result
    attempted = []

    def fail_after_second_write(store, employee_id, *args, **kwargs):
        real_save(store, employee_id, *args, **kwargs)
        attempted.append(int(employee_id))
        if int(employee_id) == ids[1]:
            raise ValueError("Сбой записи результата")

    with monkeypatch.context() as patch:
        patch.setattr(SqlSettlementStore, "save_result", fail_after_second_write)
        response = admin_client.post(f"/api/mgmt/{kind}", json=BODY)
    assert response.status_code == 200, response.text
    assert attempted == ids
    assert db.execute(closing_rows).all() == before
    assert set(db.scalars(person_audits)) == audits_before
    out = response.json()
    assert out["ok"] is False and out["stage"] == "save" and out["done"] == []
    assert [error["employee_id"] for error in out["errors"]] == [ids[1]]
    summaries = db.scalars(select(AuditLog).where(AuditLog.action == action,
                           AuditLog.target == f"{PREV.year}-{PREV.month:02d}").order_by(AuditLog.id.desc()))
    assert summaries.first().payload["employees"] == []

    retry = admin_client.post(f"/api/mgmt/{kind}", json=BODY)
    assert retry.status_code == 200 and retry.json()["ok"], retry.text
    assert sorted(row["employee_id"] for row in retry.json()["done"]) == sorted(ids)
    expected_revision = 1 if kind == "close" else 2
    assert [row.revision for row in db.execute(closing_rows)] == [expected_revision] * len(ids)


def test_failed_summary_audit_rolls_back_successful_closings(admin_client, staff, monkeypatch):
    from app.modules.timesheet.application import mgmt_screen

    _fill(admin_client, staff["bad"])
    real_audit = mgmt_screen._audit_batch

    def fail_summary(*args, **kwargs):
        real_audit(*args, **kwargs)
        raise RuntimeError("Сбой журнала итогов")

    monkeypatch.setattr(mgmt_screen, "_audit_batch", fail_summary)
    with pytest.raises(RuntimeError, match="Сбой журнала итогов"):
        admin_client.post("/api/mgmt/close", json=BODY)
    assert not any(_closed(admin_client, eid) for eid in staff.values())


def test_concurrent_close_reuses_committed_results(admin_client, staff, app_stack, monkeypatch):
    from app.modules.timesheet.application import mgmt_screen
    from tests.conftest import _login

    _fill(admin_client, staff["bad"])
    other = _login(app_stack["app"], "admin")
    gate = Barrier(2)
    real_check = mgmt_screen.check_close

    def check_in_both_requests(employee_id, *args, **kwargs):
        view = real_check(employee_id, *args, **kwargs)
        if int(employee_id) == staff["bad"]:
            gate.wait(timeout=15)
        return view

    monkeypatch.setattr(mgmt_screen, "check_close", check_in_both_requests)
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(client.post, "/api/mgmt/close", json=BODY) for client in (admin_client, other)]
        responses = [request.result(timeout=40) for request in requests]
    assert all(response.status_code == 200 for response in responses)
    first, second = sorted((response.json() for response in responses), key=lambda out: out["skipped_closed"])
    assert first["ok"] and first["skipped_closed"] == 0 and len(first["done"]) == 3
    assert second["ok"] and second["skipped_closed"] == 3 and second["done"] == []


def test_close_skips_employee_closed_between_precheck_reads(admin_client, staff, monkeypatch):
    from app.modules.timesheet.application import mgmt_screen
    from tests.period_ops import period_action

    _fill(admin_client, staff["bad"])
    eid = staff["ok1"]
    real_check = mgmt_screen.check_close

    def another_close_before_validation(employee_id, *args, **kwargs):
        if int(employee_id) == eid:
            assert period_action("close", eid, PREV.year, PREV.month)["errors"] == []
        return real_check(employee_id, *args, **kwargs)

    monkeypatch.setattr(mgmt_screen, "check_close", another_close_before_validation)
    response = admin_client.post("/api/mgmt/close", json=BODY)
    assert response.status_code == 200, response.text
    out = response.json()
    assert out["ok"] and out["skipped_closed"] == 1
    assert [row["employee_id"] for row in out["done"]] == [staff["ok2"], staff["bad"]]


def test_legacy_employment_dates_are_read_without_creating_history(admin_client, staff, db):
    from app.modules.people.application import EmploymentPeriod

    _fill(admin_client, staff["bad"])
    ids = list(staff.values())
    db.execute(delete(EmploymentPeriod).where(EmploymentPeriod.employee_id.in_(ids)))
    db.commit()
    response = admin_client.post("/api/mgmt/close", json=BODY)
    assert response.status_code == 200 and response.json()["ok"], response.text
    assert len(response.json()["done"]) == len(ids)
    assert not list(db.scalars(select(EmploymentPeriod.id).where(EmploymentPeriod.employee_id.in_(ids))))


def test_employee_ids_are_rejected(admin_client):
    for kind in ("close", "recalculate"):
        r = admin_client.post(f"/api/mgmt/{kind}", json={**BODY, "employee_ids": [1]})
        assert r.status_code == 422, r.text


def test_settings_show_who_is_not_closed(admin_client, staff, monkeypatch, db):
    """Индикатор настроек — по сотрудникам: «закрыт у N из M» и кто не закрыт."""
    from app.modules.timesheet.application import engine_settings, mgmt_screen
    from tests.period_ops import period_action

    monkeypatch.setattr(engine_settings, "period_employees", mgmt_screen.period_employees)
    assert period_action("close", staff["ok1"], PREV.year, PREV.month)["errors"] == []
    state = engine_settings.period_state_of(db, PREV)
    assert state["closed"] is True and state["complete"] is False
    assert (state["closed_count"], state["total"]) == (1, 3)
    assert state["not_closed"] == ["Порядков Тест Закрытия", "Пропусков Тест Закрытия"]
    assert state["recalc_available"] is False                # пересчёт — только у всех

    _fill(admin_client, staff["bad"])
    assert admin_client.post("/api/mgmt/close", json=BODY).json()["ok"] is True
    db.expire_all()
    state = engine_settings.period_state_of(db, PREV)
    assert state["complete"] is True and state["not_closed"] == [] and state["closed_count"] == 3
