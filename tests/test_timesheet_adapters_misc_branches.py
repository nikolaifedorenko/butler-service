"""Ветви мелких адаптеров табеля: идентификатор как строка, очистка дня без кода."""
from __future__ import annotations

import datetime as dt

from app.modules.people.application import Employee, EmploymentPeriod
from app.modules.timesheet.adapters import _db
from app.modules.timesheet.adapters.orm import TabelDay
from app.modules.timesheet.adapters.sql_timesheet_store import SqlTimesheetStore


def test_eid_returns_string():
    assert _db.eid(7) == "7" and _db.eid("7") == "7"


def test_save_day_without_code_flushes_only(db):
    emp = Employee(full_name="Чистый День")
    db.add(emp)
    db.flush()
    db.add(EmploymentPeriod(employee_id=emp.id, start_date=dt.date(2029, 1, 1), end_date=None))
    db.flush()
    store = SqlTimesheetStore(db)
    try:
        store.save_day(str(emp.id), dt.date(2029, 3, 1), "", None)   # строки нет — только flush
        assert db.query(TabelDay).filter_by(employee_id=emp.id).count() == 0
    finally:
        db.rollback()
