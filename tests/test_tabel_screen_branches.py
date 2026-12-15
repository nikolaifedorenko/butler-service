"""Ветви экрана «Табель»: перевод ValueError ячейки, предупреждения о ручных сменах,
массовая запись, период половины месяца, непокрытые дни, «Сбросить» с закрытым
сотрудником. Синтетические сотрудники удаляются за собой."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Validation
from app.core.identity import User
from app.modules.people.adapters.employment import SqlEmploymentStore
from app.modules.people.application import open_period
from app.modules.people.models import Employee, EmploymentPeriod
from app.modules.timesheet import bootstrap as time_bootstrap
from app.modules.timesheet.adapters.settings_codec import to_payload
from app.modules.timesheet.adapters.sql_tabel import worker
from app.modules.timesheet.application import tabel_screen as ts
from app.modules.timesheet.domain.settings.defaults import default_settings
from app.modules.timesheet.models import (
    BlockAssignment,
    EngineSettingsVersion,
    ScheduleShift,
    TabelDay,
)

DAY = dt.date(2093, 3, 10)
UTC = dt.UTC


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _emp(db) -> Employee:
    emp = Employee(full_name="Табель Ветки " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    open_period(SqlEmploymentStore(db), emp, dt.date(2093, 1, 1), note="тест")
    db.add(BlockAssignment(employee_id=emp.id, group="Смена 1",
                           start_date=dt.date(2093, 1, 1), end_date=None, pattern={}))
    db.commit()
    return emp


def _drop(db, emp) -> None:
    db.rollback()
    for model in (ScheduleShift, TabelDay, BlockAssignment, EmploymentPeriod):
        db.execute(delete(model).where(model.employee_id == emp.id))
    db.execute(delete(Employee).where(Employee.id == emp.id))
    db.commit()


def _manual_shift(db, emp, day: dt.date) -> ScheduleShift:
    row = ScheduleShift(employee_id=emp.id, date=day, source="manual",
                        start_utc=dt.datetime.combine(day, dt.time(8), UTC),
                        end_utc=dt.datetime.combine(day, dt.time(20), UTC))
    db.add(row)
    db.commit()
    return row


# ── ячейка ───────────────────────────────────────────────────────────────────

def test_apply_cell_value_error_is_validation(db, admin, monkeypatch):
    emp = _emp(db)
    monkeypatch.setattr(ts.timesheet_edit, "save_timesheet_day",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("плохое значение")))
    try:
        with pytest.raises(Validation, match="плохое значение"):
            ts.put_cell(time_bootstrap.tabel_store(db), admin, ts.CellIn(employee_id=emp.id, date=DAY, code="Я", hours=12))
    finally:
        _drop(db, emp)


def test_put_cell_warns_about_dropped_manual_shift(db, admin):
    emp = _emp(db)
    row = TabelDay(employee_id=emp.id, date=DAY, code="Я", plan_minutes=720)
    db.add(row)
    db.commit()
    _manual_shift(db, emp, DAY)
    try:
        warning = ts.put_cell(time_bootstrap.tabel_store(db), admin, ts.CellIn(employee_id=emp.id, date=DAY, code="ОТ"))
        assert warning is not None and "Ручные смены удалены" in warning
    finally:
        _drop(db, emp)


# ── массовая запись ──────────────────────────────────────────────────────────

def test_bulk_empty_success_and_errors(db, admin, monkeypatch):
    emp = _emp(db)
    try:
        out = ts.bulk(time_bootstrap.tabel_store(db), admin, ts.BulkIn(employee_ids=[emp.id], dates=[], code="В"))
        assert out == {"ok": True, "cells": 0, "written": 0, "warnings": [], "errors": []}
        row = TabelDay(employee_id=emp.id, date=DAY, code="Я", plan_minutes=720)
        db.add(row)
        db.commit()
        _manual_shift(db, emp, DAY)
        out = ts.bulk(time_bootstrap.tabel_store(db), admin, ts.BulkIn(employee_ids=[emp.id], dates=[DAY], code="ОТ"))
        assert out["ok"] is True
        assert any("Ручные смены удалены" in w for w in out["warnings"])
        monkeypatch.setattr(ts.timesheet_edit, "save_timesheet_day",
                            lambda *a, **k: (_ for _ in ()).throw(ValueError("сбой")))
        out = ts.bulk(time_bootstrap.tabel_store(db), admin, ts.BulkIn(employee_ids=[emp.id], dates=[DAY], code="ОТ"))
        assert out["ok"] is False and out["errors"][0]["detail"] == "сбой"
    finally:
        _drop(db, emp)


# ── период и непокрытые дни ──────────────────────────────────────────────────

def test_period_of_half_month(db):
    payload = to_payload(default_settings())
    payload["period_granularity"] = "half_month"
    ver = EngineSettingsVersion(valid_from=dt.date(2093, 3, 1), payload=payload,
                                note="половины", created_by_name="тест")
    db.add(ver)
    db.commit()
    try:
        assert ts._period_of(time_bootstrap.tabel_store(db), 2093, 3, 2).start == dt.date(2093, 3, 16)
        assert ts._period_of(time_bootstrap.tabel_store(db), 2093, 3, 1).end == dt.date(2093, 3, 15)
        assert ts._period_of(time_bootstrap.tabel_store(db), 2093, 3, None).end == dt.date(2093, 3, 31)
    finally:
        db.rollback()
        db.execute(delete(EngineSettingsVersion).where(EngineSettingsVersion.id == ver.id))
        db.commit()


def test_uncovered_lists_days_without_rows(db):
    emp = _emp(db)
    first = DAY
    period = ts.Period(first, first + dt.timedelta(days=2))
    db.add(TabelDay(employee_id=emp.id, date=first, code="В"))
    db.commit()
    try:
        assert ts._uncovered(time_bootstrap.tabel_store(db), [], period) == []
        out = ts._uncovered(time_bootstrap.tabel_store(db), [worker(emp)], period)
        assert [x["date"] for x in out] == [(first + dt.timedelta(days=1)).isoformat(),
                                            (first + dt.timedelta(days=2)).isoformat()]
    finally:
        _drop(db, emp)


# ── «Сбросить» ───────────────────────────────────────────────────────────────

def test_reset_clears_manual_and_skips_locked(db, admin, monkeypatch):
    emp = _emp(db)
    locked_emp = _emp(db)
    db.add(TabelDay(employee_id=emp.id, date=DAY, code="К", source="manual"))
    db.commit()
    monkeypatch.setattr(ts.timesheet_edit, "lock_states",
                        lambda ids, first, ports: {i: ("locked" if int(i) == locked_emp.id else "open")
                                                   for i in ids})
    dropped = [dt.date(2093, 3, 11)]
    monkeypatch.setattr(ts, "rebuild_generated_schedule",
                        lambda emp_id, period, p: type("O", (), {"manual_dropped": dropped})())
    try:
        out = ts.reset(time_bootstrap.tabel_store(db), admin, ts.ResetIn(year=2093, month=3,
                                             employee_ids=[emp.id, locked_emp.id]))
        assert out["ok"] is True and out["cleared"] == 1
        assert out["locked_skipped"] == [locked_emp.id]
        assert any("11.03" in d for d in out["manual_shifts_dropped"])
        assert db.scalar(select(TabelDay).where(TabelDay.employee_id == emp.id,
                                                TabelDay.date == DAY,
                                                TabelDay.source == "manual")) is None
    finally:
        _drop(db, emp)
        _drop(db, locked_emp)
