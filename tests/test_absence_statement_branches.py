"""Ветви заявлений по отсутствиям (timesheet/application/absence_statement.py):
стандартные часы дня без окон в Табеле (нет строк, код без часов, окно не найдено),
глобальный fallback с повреждённым правилом, сотрудник не найден, интервал без вида
словаря и без заявления, смешанные точки ввода без вида «об отсутствии», код Табеля
без настроенного заявления."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete

from app.core.errors import NotFound
from app.modules.people.models import Employee
from app.modules.timesheet.application import absence_statement
from app.modules.timesheet.composition import absence_ports
from app.modules.timesheet.models import ScheduleAbsence, ShiftType, TabelDay

DAY = dt.date(2029, 3, 10)
BAD_ID = 10**9 + 7


def _emp(db) -> Employee:
    e = Employee(full_name="Отгулов " + uuid.uuid4().hex[:6], schedule_group="Смена 1")
    db.add(e)
    db.commit()
    return e


def _drop(db, e: Employee) -> None:
    db.rollback()
    db.execute(delete(TabelDay).where(TabelDay.employee_id == e.id))
    db.execute(delete(ScheduleAbsence).where(ScheduleAbsence.employee_id == e.id))
    db.execute(delete(Employee).where(Employee.id == e.id))
    db.commit()


def test_standard_hours_fall_back_to_default_rule(db):
    emp = _emp(db)
    try:
        value, source = absence_statement.standard_day_hours(
            absence_ports(db), absence_statement.st_day(absence_ports(db), DAY), emp, DAY)
        assert source == "default" and value > 0
    finally:
        _drop(db, emp)


def test_standard_hours_default_rule_corrupt(db, monkeypatch):
    """Повреждённое правило объекта не роняет вывод — берём встроенное значение."""
    emp = _emp(db)
    try:
        monkeypatch.setattr(absence_statement, "load_rules",
                            lambda db_: {"timeoff_default_hours": "много"})
        value, source = absence_statement.standard_day_hours(
            absence_ports(db), absence_statement.st_day(absence_ports(db), DAY), emp, DAY)
        assert source == "default" and value > 0
    finally:
        _drop(db, emp)


def test_standard_hours_skip_rows_without_windows(db):
    """Строки Табеля без часов (код «В») и с окном вне справочника пропускаются."""
    emp = _emp(db)
    try:
        db.add_all([
            TabelDay(employee_id=emp.id, date=DAY - dt.timedelta(days=1), code="В", plan_minutes=0),
            TabelDay(employee_id=emp.id, date=DAY, code="Я", plan_minutes=30),   # «Я 0,5» — окна нет
        ])
        db.commit()
        value, source = absence_statement.standard_day_hours(
            absence_ports(db), absence_statement.st_day(absence_ports(db), DAY), emp, DAY)
        assert source == "default"
    finally:
        _drop(db, emp)


def test_standard_hours_from_day_window(db):
    """Окно значения Табеля дня — первый источник часов."""
    emp = _emp(db)
    try:
        db.add(TabelDay(employee_id=emp.id, date=DAY, code="Я", plan_minutes=720))
        db.commit()
        value, source = absence_statement.standard_day_hours(
            absence_ports(db), absence_statement.st_day(absence_ports(db), DAY), emp, DAY)
        assert (value, source) == (12.0, "window_of_day")
    finally:
        _drop(db, emp)


def test_timeoff_hours_unknown_employee(db):
    with pytest.raises(NotFound, match="Сотрудник не найден"):
        absence_statement.timeoff_hours(absence_ports(db), BAD_ID, DAY)


def test_interval_info_without_kind_or_document(db, monkeypatch):
    """Запись без вида словаря либо с видом без заявления в печать не входит."""
    emp = _emp(db)
    kind = ShiftType(code="U" + uuid.uuid4().hex[:8], name="Отпросился", kind="absence", doc_type="")
    db.add(kind)
    db.commit()
    at = dt.datetime(2029, 3, 10, 14, 0)
    try:
        no_kind_id = ScheduleAbsence(employee_id=emp.id, kind_id=None,
                                     start_utc=at.astimezone(dt.UTC), end_utc=(at + dt.timedelta(hours=2)).astimezone(dt.UTC))
        assert absence_statement._interval_info(absence_ports(db), emp, no_kind_id) is None
        no_kind = ScheduleAbsence(employee_id=emp.id, kind_id=BAD_ID,
                                  start_utc=at.astimezone(dt.UTC), end_utc=(at + dt.timedelta(hours=2)).astimezone(dt.UTC))
        assert absence_statement._interval_info(absence_ports(db), emp, no_kind) is None
        no_doc = ScheduleAbsence(employee_id=emp.id, kind_id=kind.id,
                                 start_utc=at.astimezone(dt.UTC), end_utc=(at + dt.timedelta(hours=2)).astimezone(dt.UTC))
        monkeypatch.setattr(absence_statement, "doc_type_of_absence", lambda *a: "")
        assert absence_statement._interval_info(absence_ports(db), emp, no_doc) is None
    finally:
        db.rollback()
        db.execute(delete(ShiftType).where(ShiftType.id == kind.id))
        db.commit()


def test_absence_period_mixed_doc_types_falls_back(db, monkeypatch):
    """Смешанные точки ввода без вида «об отсутствии» — заявление первого интервала."""
    emp = _emp(db)
    r1 = ScheduleAbsence(employee_id=emp.id, kind_id=1,
                         start_utc=dt.datetime(2029, 3, 10, 14, 0, tzinfo=dt.UTC),
                         end_utc=dt.datetime(2029, 3, 10, 16, 0, tzinfo=dt.UTC))
    r2 = ScheduleAbsence(employee_id=emp.id, kind_id=1,
                         start_utc=dt.datetime(2029, 3, 10, 18, 0, tzinfo=dt.UTC),
                         end_utc=dt.datetime(2029, 3, 10, 20, 0, tzinfo=dt.UTC))
    db.add_all([r1, r2])
    db.commit()

    def iv(db_, e, r):
        return {"id": r.id, "start": "2029-03-10", "end": "2029-03-10",
                "from_time": "14:00", "until_time": "16:00", "hours": 2.0,
                "hours_source": "absence_interval", "whole_shift": False,
                "kind": {}, "note": "", "doc_type": "aaa" if r.id == r1.id else "bbb"}

    try:
        monkeypatch.setattr(absence_statement, "_interval_info", iv)
        monkeypatch.setattr("app.modules.timesheet.composition.statement_kind_exists", lambda db_, code: False)
        out = absence_statement.absence_period(absence_ports(db), emp.id, DAY)
        assert out["doc_type"] == "aaa"
    finally:
        _drop(db, emp)


def test_absence_period_code_without_statement(db):
    """Код Табеля без настроенного заявления — понятный отказ."""
    emp = _emp(db)
    try:
        db.add(TabelDay(employee_id=emp.id, date=DAY, code="В", plan_minutes=0))
        db.commit()
        with pytest.raises(NotFound, match="не настроен тип заявления"):
            absence_statement.absence_period(absence_ports(db), emp.id, DAY)
    finally:
        _drop(db, emp)


def test_standard_day_hours_prefers_timesheet_mode(db):
    """Есть строки Табеля за 90 дней — режим определяется по ним (timesheet_mode)."""
    import datetime as dt

    from app.modules.people.models import Employee, EmploymentPeriod
    from app.modules.timesheet.application.absence_statement import standard_day_hours
    from app.modules.timesheet.domain.settings.defaults import default_settings
    from app.modules.timesheet.models import TabelDay

    emp = Employee(full_name="Режим Табеля")
    db.add(emp)
    db.flush()
    db.add(EmploymentPeriod(employee_id=emp.id, start_date=dt.date(2029, 1, 1), end_date=None))
    db.add(TabelDay(employee_id=emp.id, date=dt.date(2029, 2, 10), code="Я", plan_minutes=720))
    db.flush()
    try:
        hours, source = standard_day_hours(absence_ports(db), default_settings(), emp, dt.date(2029, 3, 1))
        assert source == "timesheet_mode" and hours == 12.0
    finally:
        db.rollback()
