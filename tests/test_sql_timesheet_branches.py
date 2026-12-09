"""Ветви адаптера табеля (timesheet/adapters/sql_timesheet.py): неизвестный
сотрудник — пусто, пустой список сотрудников — пустые ответы."""
from __future__ import annotations

import datetime as dt

from app.modules.timesheet.adapters.sql_timesheet import SqlTimesheetAdapter, tabel_rows
from app.modules.timesheet.domain.types.entities import Period

PERIOD = Period(dt.date(2029, 3, 1), dt.date(2029, 3, 31))


def test_unknown_employee_has_no_days(db):
    assert SqlTimesheetAdapter(db).days("999999", PERIOD) == []


def test_empty_employee_list_has_no_codes(db):
    assert SqlTimesheetAdapter(db).codes_for([], PERIOD) == {}


def test_tabel_rows_empty_ids(db):
    assert tabel_rows(db, [], dt.date(2029, 3, 1), dt.date(2029, 3, 31)) == {}
