"""Ветви автозаполнения Табеля из циклов (timesheet/application/tabel_fill.py):
ручная ячейка шаблона, некорректный цикл, выходной день, пустое значение, значение
вне справочника окон, код без часов; ручная строка сохраняется (skipped) и
перезаписывается по overwrite."""
from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from types import SimpleNamespace

from sqlalchemy import delete, select

from app.core.identity import User
from app.modules.people.adapters.employment import SqlEmploymentStore
from app.modules.people.application import Employee, EmploymentPeriod, open_period
from app.modules.timesheet.application import tabel_fill as tf
from app.modules.timesheet.application.catalog import BlockAssignment, TabelDay
from app.modules.timesheet.domain.settings.defaults import default_settings
from app.modules.timesheet.domain.settings.types import Window

DAY = dt.date(2029, 3, 10)


def _admin(db):
    user = db.scalar(select(User).where(User.username == "admin"))
    return user.id


def test_value_for_day_manual_pattern(db, monkeypatch):
    monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "manual"})
    assert tf._value_for_day(db, SimpleNamespace(id=1), DAY, default_settings(), {}, None) == (None, 0, "")


def test_value_for_day_broken_cycle(db, monkeypatch):
    monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "cycle", "value": "Я 12"})
    monkeypatch.setattr(tf, "working_flag", lambda *a, **k: (_ for _ in ()).throw(ValueError("битый цикл")))
    code, minutes, warn = tf._value_for_day(db, SimpleNamespace(id=1), DAY, default_settings(), {}, None)
    assert code is None and "некорректный цикл" in warn


def test_value_for_day_off_and_empty_value(db, monkeypatch):
    monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "cycle", "value": "Я 12"})
    monkeypatch.setattr(tf, "working_flag", lambda *a, **k: False)
    assert tf._value_for_day(db, SimpleNamespace(id=1), DAY, default_settings(), {}, None) == ("В", 0, "")
    monkeypatch.setattr(tf, "working_flag", lambda *a, **k: True)
    monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "cycle", "value": "  "})
    _, _, warn = tf._value_for_day(db, SimpleNamespace(id=1), DAY, default_settings(), {}, None)
    assert "не задано значение" in warn


def test_value_for_day_window_and_hours_policy(db, monkeypatch):
    st = default_settings()
    monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "cycle", "value": "ZZZ 8"})
    monkeypatch.setattr(tf, "working_flag", lambda *a, **k: True)
    _, _, warn = tf._value_for_day(db, SimpleNamespace(id=1), DAY, st, {}, None)
    assert "нет в справочнике рабочих окон" in warn
    st2 = dataclasses.replace(st, windows={"X 8": Window(8 * 60, 16 * 60)})
    monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "cycle", "value": "X 8"})
    _, _, warn = tf._value_for_day(db, SimpleNamespace(id=1), DAY, st2, {}, None)
    assert "не несёт часов" in warn


def _emp_with_demo_cycle(db) -> Employee:
    ivanov = db.scalar(select(Employee).where(Employee.full_name.like("Иванов%")))
    src = db.scalar(select(BlockAssignment).where(BlockAssignment.employee_id == ivanov.id))
    emp = Employee(full_name="Циклов " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    open_period(SqlEmploymentStore(db), emp, DAY - dt.timedelta(days=90))
    db.add(BlockAssignment(employee_id=emp.id, group=src.group, start_date=src.start_date,
                           end_date=None, pattern=src.pattern))
    db.commit()
    return emp


def _drop(db, emp) -> None:
    db.rollback()
    db.execute(delete(TabelDay).where(TabelDay.employee_id == emp.id))
    db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
    db.execute(delete(EmploymentPeriod).where(EmploymentPeriod.employee_id == emp.id))
    db.execute(delete(Employee).where(Employee.id == emp.id))
    db.commit()


def test_fill_keeps_manual_row_unless_overwrite(db):
    emp = _emp_with_demo_cycle(db)
    try:
        first = DAY - dt.timedelta(days=20)      # прошлый день: цикл не будущий
        db.add(TabelDay(employee_id=emp.id, date=first, code="ОТ", plan_minutes=0,
                        source="manual", note="ручная строка"))
        db.commit()
        st = default_settings()
        out = tf.fill_timesheet_from_cycles(db, [emp], first, first + dt.timedelta(days=2),
                                            st=st, overwrite=False, actor_id=_admin(db))
        row = db.scalar(select(TabelDay).where(TabelDay.employee_id == emp.id, TabelDay.date == first))
        assert out["skipped"] >= 1 and row.code == "ОТ" and row.source == "manual"
        out = tf.fill_timesheet_from_cycles(db, [emp], first, first + dt.timedelta(days=2),
                                            st=st, overwrite=True, actor_id=_admin(db))
        row = db.scalar(select(TabelDay).where(TabelDay.employee_id == emp.id, TabelDay.date == first))
        assert out["written"] >= 1 and row.source == "cycle"
    finally:
        _drop(db, emp)


def test_fill_collects_day_warnings(db, monkeypatch):
    """Предупреждение дня (значение вне справочника окон) попадает в ответ fill."""
    emp = _emp_with_demo_cycle(db)
    try:
        day = DAY - dt.timedelta(days=20)
        monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "cycle", "value": "ZZZ 8"})
        monkeypatch.setattr(tf, "working_flag", lambda *a, **k: True)
        out = tf.fill_timesheet_from_cycles(db, [emp], day, day, st=default_settings(),
                                            overwrite=False, actor_id=_admin(db))
        assert out["warnings"] and emp.display_name in out["warnings"][0]
    finally:
        _drop(db, emp)


def test_fill_none_code_keeps_existing_row(db, monkeypatch):
    """День без значения (ручной шаблон): строка не трогается, счётчики не растут."""
    emp = _emp_with_demo_cycle(db)
    try:
        day = DAY - dt.timedelta(days=20)
        db.add(TabelDay(employee_id=emp.id, date=day, code="ОТ", plan_minutes=0, source="manual"))
        db.commit()
        monkeypatch.setattr(tf, "pattern_for_date", lambda *a, **k: {"kind": "manual"})
        out = tf.fill_timesheet_from_cycles(db, [emp], day, day, st=default_settings(),
                                            overwrite=False, actor_id=_admin(db))
        row = db.scalar(select(TabelDay).where(TabelDay.employee_id == emp.id, TabelDay.date == day))
        assert out["written"] == 0 and out["skipped"] == 0 and row.source == "manual"
    finally:
        _drop(db, emp)
