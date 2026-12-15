"""Контракт хранения данных одной операции."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Protocol

from .records import (
    Employee,
    ScheduleAbsence,
    ShiftType,
    TabelDay,
)


class AbsenceRecords(Protocol):
    def employee(self, employee_id: int) -> Employee | None: ...
    def day(self, employee_id: int, date: dt.date) -> TabelDay | None: ...
    def days(self, employee_id: int, since: dt.date, day: dt.date) -> Sequence[TabelDay]: ...
    def all_days(self, employee_id: int) -> Sequence[TabelDay]: ...
    def shift(self, kind_id: int) -> ShiftType | None: ...
    def absences(self, employee_id: int, day_lo: dt.datetime, day_hi: dt.datetime) -> Sequence[ScheduleAbsence]: ...
