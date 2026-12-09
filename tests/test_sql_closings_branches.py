"""Ветви хранилища закрытий периодов (timesheet/adapters/sql_closings.py): чтения
без сохранённого закрытия (входы, результат, мета), запись банка закрытия без
записи, отказ сохранения результата при пересечении с существующим закрытием."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import delete, select

from app.modules.people.application import Employee
from app.modules.timesheet.adapters.orm import PeriodClosing
from app.modules.timesheet.adapters.sql_closings import SqlSettlementStore
from app.modules.timesheet.application.months import month_period
from app.modules.timesheet.domain.types.entities import Period
from app.modules.timesheet.ports.settlement_store import ClosingBoundsMismatchError

BAD = "999999999"


def test_reads_without_closing_return_none(db):
    store = SqlSettlementStore(db, None)
    period = month_period(2029, 3)
    assert store.closing_inputs(BAD, period) is None
    assert store.load_result(BAD, period) is None
    assert store.saved_meta(BAD, period) is None
    from app.modules.timesheet.adapters.sql_closings import SqlBankWrite

    SqlBankWrite(db).save_closing_bank(BAD, period, 60)   # записи нет — без изменений


def test_save_result_rejects_overlapping_closing(db):
    emp = db.scalar(select(Employee).where(Employee.full_name.like("Иванов%")))
    jan = month_period(2029, 1)
    overlapping = Period(dt.date(2029, 1, 15), dt.date(2029, 2, 15))
    row = PeriodClosing(employee_id=emp.id, period_start=jan.start, period_end=jan.end, revision=0)
    db.add(row)
    db.commit()
    try:
        store = SqlSettlementStore(db, None)
        with pytest.raises(ClosingBoundsMismatchError):
            store.save_result(str(emp.id), overlapping, None, None, None, [], step_minutes=60)
    finally:
        db.execute(delete(PeriodClosing).where(PeriodClosing.employee_id == emp.id))
        db.commit()


def test_deferred_block_round_trip():
    """Отложенный блок: словарь → домен → словарь без потерь."""
    from app.modules.timesheet.adapters import sql_closings
    from app.modules.timesheet.domain.types.entities import DeferredBlock

    block = DeferredBlock(dt.date(2029, 3, 1), "ДЯ", 90)
    assert sql_closings._block(sql_closings._block_dict(block)) == block
