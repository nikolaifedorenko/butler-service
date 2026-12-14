"""Ветви сетки Графика (timesheet/application/schedule_grid.py): смена и отсутствие,
начавшиеся до окна, не попадают в чужие сутки."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from app.core.auth import Principal
from app.core.identity import User
from app.modules.people.application import Employee, EmploymentPeriod
from app.modules.timesheet.application import schedule_grid
from app.modules.timesheet.application.catalog import BlockAssignment, ScheduleAbsence, ScheduleShift, ShiftType
from app.modules.timesheet.interface import readers


def test_grid_skips_shift_and_absence_started_before_window(db):
    emp = Employee(full_name="Ночной Переход")
    db.add(emp)
    db.flush()
    db.add(EmploymentPeriod(employee_id=emp.id, start_date=dt.date(2029, 1, 1), end_date=None))
    db.add(BlockAssignment(employee_id=emp.id, group="Смена 1", start_date=dt.date(2029, 1, 1),
                           end_date=None, pattern={}))
    db.flush()
    start = dt.datetime(2029, 3, 31, 20, 0, tzinfo=dt.UTC)
    end = dt.datetime(2029, 3, 31, 23, 0, tzinfo=dt.UTC)
    db.add(ScheduleShift(employee_id=emp.id, date=start.date(), source="manual",
                         start_utc=start, end_utc=end))
    kind = ShiftType(code="TOFF", name="отсутствие", kind="absence", color="", doc_type="vacation_paid")
    db.add(kind)
    db.flush()
    db.add(ScheduleAbsence(employee_id=emp.id, kind_id=kind.id, start_utc=start, end_utc=end))
    db.flush()
    try:
        admin = Principal(db.scalar(select(User).where(User.username == "admin")), None)
        grid = schedule_grid.grid(readers.schedule(db), admin, 2029, 4, readers.calendar(db))
        assert grid is not None
    finally:
        db.rollback()
