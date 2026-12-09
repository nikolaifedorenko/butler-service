"""Ветви адаптера отметок (timesheet/adapters/sql_punch.py): санация чередования
(повторный «пришёл», повторный «ушёл», «ушёл» без открытой сессии), выборка
без нижней границы окна."""
from __future__ import annotations

import datetime as dt

from app.modules.people.application import Employee
from app.modules.timesheet.adapters.orm import Punch
from app.modules.timesheet.adapters.sql_punch import SqlPunchAdapter, sanitize
from app.modules.timesheet.domain.types.entities import Mark

NOW = dt.datetime(2029, 3, 10, 12, 0, tzinfo=dt.UTC)


def _mark(kind: str, day: int, hour: int = 8) -> Mark:
    return Mark("7", dt.datetime(2029, 3, day, hour, tzinfo=dt.UTC), kind)


def test_sanitize_skips_double_in():
    """Повторный «пришёл» — держим первый."""
    assert [m.kind for m in sanitize([_mark("in", 1), _mark("in", 1, 9)], None)] == ["in"]


def test_sanitize_keeps_last_double_out():
    """Повторный «ушёл» при открытой сессии — держим последний."""
    out = sanitize([_mark("in", 1), _mark("out", 1, 18), _mark("out", 1, 20)], None)
    assert [m.at_utc.hour for m in out] == [8, 20]


def test_sanitize_skips_out_without_opening():
    """«Ушёл» без открытой сессии — пропуск, сессия начинается со следующего «пришёл»."""
    out = sanitize([_mark("out", 1), _mark("in", 1, 9)], None)
    assert [m.kind for m in out] == ["in"]


def test_rows_without_lower_bound_reads_all(db):
    """Окно prefetch не совпало — выборка без нижней границы."""
    emp = Employee(full_name="Отметочный Безграничник")
    db.add(emp)
    db.flush()
    base = dt.datetime(2029, 3, 1, 8, tzinfo=dt.UTC)
    db.add_all([Punch(employee_id=emp.id, ts=base, kind="IN", source="manual"),
                Punch(employee_id=emp.id, ts=base + dt.timedelta(days=1), kind="OUT", source="manual")])
    db.flush()
    try:
        adapter = SqlPunchAdapter(db, NOW)
        adapter.prefetch(["999999"], NOW - dt.timedelta(days=5), NOW - dt.timedelta(days=4))
        rows = adapter._rows(str(emp.id), None, NOW)          # lo=None — ветвь [79,81]
        assert len(rows) == 2
    finally:
        db.rollback()
