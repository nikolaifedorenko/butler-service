"""Ветви адаптера трудоустройств (timesheet/adapters/sql_employment.py): активный
сотрудник без записей — бессрочно трудоустроен; популяция доски: сотрудник без
записей считается трудоустроенным, при нескольких периодах проверяются все."""
from __future__ import annotations

import datetime as dt

from app.modules.people.models import Employee, EmploymentPeriod
from app.modules.timesheet.adapters.sql_employment import SqlEmploymentAdapter
from app.modules.timesheet.domain.types.entities import Period

PERIOD = Period(dt.date(2029, 3, 1), dt.date(2029, 3, 31))


def test_employment_without_periods_treats_active_as_permanent(db, monkeypatch):
    """Активный сотрудник без записей о трудоустройстве — бессрочно трудоустроен.
    Шов на _rows: адаптер иначе подставляет legacy-период, и ветка не достижима."""
    emp = Employee(full_name="Вечный Трудовик", active=True)
    db.add(emp)
    db.flush()
    monkeypatch.setattr(SqlEmploymentAdapter, "_rows", lambda self, emp_id: [])
    try:
        employment = SqlEmploymentAdapter(db).employment(str(emp.id), PERIOD)
        assert employment.start == dt.date(1900, 1, 1) and employment.end is None
    finally:
        db.rollback()


def test_active_employees_counts_recordless_and_multirecord(db):
    plain = Employee(full_name="БезЗаписей Трудовик")
    moved = Employee(full_name="Переведённый Трудовик")
    rehired = Employee(full_name="ПовторноНанятый Трудовик")
    db.add_all([plain, moved, rehired])
    db.flush()
    db.add_all([
        EmploymentPeriod(employee_id=moved.id, start_date=dt.date(2020, 1, 1),
                         end_date=dt.date(2021, 1, 1)),
        EmploymentPeriod(employee_id=moved.id, start_date=dt.date(2029, 3, 5), end_date=None),
        EmploymentPeriod(employee_id=rehired.id, start_date=dt.date(2020, 1, 1),
                         end_date=dt.date(2021, 1, 1)),
        EmploymentPeriod(employee_id=rehired.id, start_date=dt.date(2029, 3, 11), end_date=None),
    ])
    db.flush()
    try:
        on_board = SqlEmploymentAdapter(db).active_employees(dt.date(2029, 3, 10))
        assert str(plain.id) in on_board and str(moved.id) in on_board
        assert str(rehired.id) not in on_board
    finally:
        db.rollback()


def test_inactive_without_history_hidden_from_board_and_period(db):
    from app.modules.timesheet.adapters.sql_screens import period_employees

    inactive = Employee(full_name="Без истории", active=False)
    db.add(inactive)
    db.flush()
    try:
        assert str(inactive.id) not in SqlEmploymentAdapter(db).active_employees(PERIOD.start)
        assert period_employees(db, PERIOD.start, PERIOD.start, [inactive.id]) == []
    finally:
        db.rollback()


def test_board_excludes_dismissed_but_period_includes_last_day(db):
    from app.modules.timesheet.adapters.sql_screens import period_employees

    employee = Employee(full_name="Последний день", active=False, dismissed_at=PERIOD.end)
    db.add(employee)
    db.flush()
    db.add(EmploymentPeriod(employee_id=employee.id, start_date=PERIOD.start, end_date=PERIOD.end))
    db.flush()
    try:
        assert str(employee.id) not in SqlEmploymentAdapter(db).active_employees(PERIOD.end)
        assert period_employees(db, PERIOD.end, PERIOD.end, [employee.id]) == [employee]
    finally:
        db.rollback()
