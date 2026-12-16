"""Данные для плана отметки, календаря оплаты и банка часов."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from app.core.principal import Principal

from ..domain.types.entities import Period
from .engine import EnginePorts
from .screens import Absence, Shift


class PlanReader(Protocol):
    def shifts(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> list[Shift]: ...
    def absences(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> list[Absence]: ...


class CalendarReader(Protocol):
    def double_days(self, start: dt.date, end: dt.date) -> list[tuple[dt.date, str]]: ...


class ClosingReader(Protocol):
    def last_closing(self, employee_id: int) -> tuple[int, Period] | None: ...


@dataclass(frozen=True, slots=True)
class PunchReaders:
    """План и закрытый остаток в одной сессии запроса отметки."""

    plan: PlanReader
    closing: ClosingReader


@dataclass(frozen=True, slots=True)
class NewAdjustment:
    employee_id: int
    hours: float
    effective_date: dt.date
    note: str
    reason_code: str
    author_id: int
    author_name: str
    created_at: dt.datetime


class AdjustmentRow(Protocol):
    id: int
    employee_id: int
    hours: float
    effective_date: dt.date
    note: str
    reason_code: str
    author_name: str
    created_at: dt.datetime


class BankEntries[Row: AdjustmentRow](ClosingReader, Protocol):
    """Операции одной сессии. Идентификатор новой строки доступен после flush."""

    def transaction(self) -> AbstractContextManager[None]: ...
    def employee_exists(self, employee_id: int) -> bool: ...
    def engine(self, principal: Principal, now: dt.datetime) -> EnginePorts: ...
    def lock(self, employee_id: int) -> None: ...
    def add(self, data: NewAdjustment) -> Row: ...
    def find(self, adjustment_id: int) -> Row | None: ...
    def delete(self, row: Row) -> None: ...
    def audit(self, principal: Principal, action: str, target: str, data: dict) -> None: ...
    def flush(self) -> None: ...
