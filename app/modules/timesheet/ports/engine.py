"""Набор портов, с которыми работают use case'ы (инфраструктура доставки; ClockPort
не вводится — now передаётся параметром, v7.1/F-15)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .absence import AbsencePort
from .bank import BankPort
from .bank_write import BankWritePort
from .carry_over import CarryOverPort
from .employment import EmploymentPort
from .punch import PunchPort
from .schedule_store import ScheduleStorePort
from .settings import SettingsPort
from .settlement_store import SettlementStorePort
from .shift import ShiftPort
from .timesheet import TimesheetPort
from .timesheet_store import TimesheetStorePort
from .unit_of_work import UnitOfWork


@dataclass(frozen=True)
class EnginePorts:
    timesheet: TimesheetPort
    punch: PunchPort
    shift: ShiftPort
    absence: AbsencePort
    bank: BankPort
    employment: EmploymentPort
    settings: SettingsPort
    carry_over: CarryOverPort
    store: SettlementStorePort
    bank_write: BankWritePort
    schedule_store: ScheduleStorePort
    timesheet_store: TimesheetStorePort
    unit_of_work: Callable[[], UnitOfWork]
