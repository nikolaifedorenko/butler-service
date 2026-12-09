"""Ветви timesheet/application/engine_common.py: period_employees — сотрудник,
трудоустроенный в середине окна, виден; период целиком вне окна — не виден."""
from __future__ import annotations

import datetime as dt

from app.modules.people.application import Employee, EmploymentPeriod
from app.modules.timesheet.application import engine_common


def test_period_employees_window_branches(db):
    inside = Employee(full_name="Трудоустроен Середина")
    outside = Employee(full_name="Период Вне Окна")
    no_periods = Employee(full_name="Без Периодов")
    db.add_all([inside, outside, no_periods])
    db.flush()
    db.add(EmploymentPeriod(employee_id=inside.id, start_date=dt.date(2029, 3, 3), end_date=None))
    db.add(EmploymentPeriod(employee_id=outside.id, start_date=dt.date(2029, 1, 1),
                            end_date=dt.date(2029, 1, 10)))
    db.flush()
    try:
        out = engine_common.period_employees(db, dt.date(2029, 3, 1), dt.date(2029, 3, 7))
        ids = [e.id for e in out]
        assert inside.id in ids       # трудоустроен 03.03 — хотя бы один день окна подошёл
        assert outside.id not in ids  # период целиком до окна — цикл завершился без совпадения
        assert no_periods.id in ids   # периодов нет — решает флаг active
    finally:
        db.rollback()
