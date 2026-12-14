"""Контракт периодов работы. Все изменения остаются в транзакции вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol


class Worker(Protocol):
    id: int
    hired_at: dt.date | None
    dismissed_at: dt.date | None
    active: bool


class Period(Protocol):
    employee_id: int
    start_date: dt.date
    end_date: dt.date | None
    note: str


@dataclass
class PeriodData:
    """Данные периода, в том числе для чтения старой карточки без записи в базу."""

    employee_id: int
    start_date: dt.date
    end_date: dt.date | None
    note: str


class EmploymentStore(Protocol):
    def periods(self, employee_id: int) -> list[Period]: ...
    def current(self, employee_id: int) -> Period | None: ...
    def add(self, data: PeriodData, user_id: int | None, created_at: dt.datetime) -> Period: ...
    def delete(self, period: Period) -> None: ...
    def flush(self) -> None: ...
