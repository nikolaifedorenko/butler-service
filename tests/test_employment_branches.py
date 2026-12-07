"""Ветви периодов работы (people/application/employment.py): ранний возврат
существующих периодов, повторный приём при живом периоде (тот же старт — вернуть
как есть, раньше — расширить, позже — закрыть старый и открыть новый), увольнение
раньше начала периода удаляет его, пустая заметка не перезаписывает прежнюю."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import delete

from app.modules.people.application import employment
from app.modules.people.application.catalog import Employee, EmploymentPeriod


def _emp(db) -> Employee:
    e = Employee(full_name="Периодов " + uuid.uuid4().hex[:6])
    db.add(e)
    db.flush()
    return e


def _drop(db, e: Employee) -> None:
    db.rollback()
    db.execute(delete(EmploymentPeriod).where(EmploymentPeriod.employee_id == e.id))
    db.execute(delete(Employee).where(Employee.id == e.id))
    db.commit()


def test_ensure_periods_keeps_existing(db):
    emp = _emp(db)
    try:
        p = EmploymentPeriod(employee_id=emp.id, start_date=dt.date(2029, 1, 1), note="первый")
        db.add(p)
        db.commit()
        recs = employment.ensure_periods(db, emp)
        assert [r.id for r in recs] == [p.id]
        assert len(employment.periods_of(db, emp.id)) == 1
    finally:
        _drop(db, emp)


def test_open_period_same_start_returns_current(db):
    emp = _emp(db)
    try:
        p = employment.open_period(db, emp, dt.date(2029, 1, 10), note="приём")
        again = employment.open_period(db, emp, dt.date(2029, 1, 10), note="другой")
        assert again.id == p.id and again.note == "приём"
    finally:
        _drop(db, emp)


def test_open_period_extends_to_earlier_start(db):
    emp = _emp(db)
    try:
        p = employment.open_period(db, emp, dt.date(2029, 2, 1))
        extended = employment.open_period(db, emp, dt.date(2029, 1, 15), note="уточнение")
        assert extended.id == p.id
        assert extended.start_date == dt.date(2029, 1, 15)
        assert extended.note == "уточнение"
    finally:
        _drop(db, emp)


def test_open_period_after_current_closes_it(db):
    emp = _emp(db)
    try:
        old = employment.open_period(db, emp, dt.date(2029, 1, 10))
        new = employment.open_period(db, emp, dt.date(2029, 3, 1))
        assert new.id != old.id
        assert old.end_date == dt.date(2029, 2, 28)
        assert new.end_date is None
    finally:
        _drop(db, emp)


def test_close_period_before_start_deletes_it(db):
    emp = _emp(db)
    try:
        employment.open_period(db, emp, dt.date(2029, 2, 1))
        employment.close_period(db, emp, dt.date(2029, 1, 15))
        assert employment.periods_of(db, emp.id) == []
    finally:
        _drop(db, emp)


def test_close_period_keeps_note_when_not_passed(db):
    emp = _emp(db)
    try:
        p = employment.open_period(db, emp, dt.date(2029, 1, 10), note="приказ №7")
        employment.close_period(db, emp, dt.date(2029, 2, 1))
        assert p.end_date == dt.date(2029, 2, 1)
        assert p.note == "приказ №7"
    finally:
        _drop(db, emp)
