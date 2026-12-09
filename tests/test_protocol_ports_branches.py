"""Ветви портов (typing.Protocol): тело объявления порта выполняется при прямом вызове
через непривязанный метод — это документирует контракт «по умолчанию ничего»."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from app.modules.stays.ports.duty import DutyPort
from app.modules.timesheet.domain.types.entities import DeferredBlock, Minutes, Period
from app.modules.timesheet.ports.bank_write import BankWritePort
from app.modules.timesheet.ports.carry_over import CarryOverPort
from app.modules.timesheet.ports.schedule_store import ScheduleStorePort
from app.modules.timesheet.ports.timesheet_store import TimesheetStorePort

PERIOD = Period(dt.date(2029, 3, 1), dt.date(2029, 3, 31))
SELF = SimpleNamespace()


def test_duty_port_default_body():
    assert DutyPort.duty(SELF, [1], PERIOD.start, PERIOD.end) is None


def test_bank_write_port_default_body():
    assert BankWritePort.save_closing_bank(SELF, "7", PERIOD, Minutes(0)) is None


def test_carry_over_port_default_bodies():
    assert CarryOverPort.load_deferred(SELF, "7", PERIOD) is None
    assert CarryOverPort.save_deferred(SELF, "7", PERIOD, [DeferredBlock(PERIOD.start, "ДЯ", 0)]) is None


def test_schedule_store_port_default_bodies():
    assert ScheduleStorePort.load_entries(SELF, None, PERIOD) is None
    assert ScheduleStorePort.save_manual(SELF, "7", PERIOD.start, ()) is None
    assert ScheduleStorePort.drop_manual(SELF, "7", PERIOD.start) is None
    assert ScheduleStorePort.replace_generated(SELF, "7", PERIOD, ()) is None


def test_timesheet_store_port_default_body():
    assert TimesheetStorePort.save_day(SELF, "7", PERIOD.start, "Я", Minutes(0)) is None
