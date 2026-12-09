"""Ветви индекса блоков (timesheet/adapters/block_assignments.py): выборка по списку
сотрудников, выбор последнего блока из нескольких действующих."""
from __future__ import annotations

import datetime as dt

from app.modules.people.application import Employee
from app.modules.timesheet.adapters.block_assignments import BlockIndex
from app.modules.timesheet.adapters.orm import BlockAssignment


def _emp_with_two_blocks(db):
    emp = Employee(full_name="Два Блока " + dt.datetime.now().strftime("%H%M%S"))
    db.add(emp)
    db.flush()
    db.add_all([
        BlockAssignment(employee_id=emp.id, group="Смена 1", start_date=dt.date(2029, 1, 1),
                        end_date=None, pattern={}),
        BlockAssignment(employee_id=emp.id, group="Смена 2", start_date=dt.date(2029, 2, 1),
                        end_date=None, pattern={}),
        BlockAssignment(employee_id=emp.id, group="Старая", start_date=dt.date(2028, 1, 1),
                        end_date=dt.date(2028, 12, 31), pattern={}),
        BlockAssignment(employee_id=emp.id, group="Равная", start_date=dt.date(2029, 2, 1),
                        end_date=None, pattern={}),
    ])
    db.flush()
    return emp


def test_block_index_load_for_employees_and_latest_block(db):
    emp = _emp_with_two_blocks(db)
    try:
        index = BlockIndex.load(db, [emp.id])
        best = index.for_date(emp.id, dt.date(2029, 3, 1))
        assert best is not None and best.group == "Смена 2"
        whole = BlockIndex.load(db, None)
        assert whole.for_date(emp.id, dt.date(2029, 3, 1)).group == "Смена 2"
    finally:
        db.rollback()
