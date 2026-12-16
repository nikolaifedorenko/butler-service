"""Контракт периодов работы. Все изменения остаются в транзакции вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from typing import Protocol

from ..domain.employment import Period as Period
from ..domain.employment import PeriodData as PeriodData
from ..domain.employment import Worker as Worker


class EmploymentStore(Protocol):
    def periods(self, employee_id: int) -> list[Period]: ...
    def current(self, employee_id: int) -> Period | None: ...
    def add(self, data: PeriodData, user_id: int | None, created_at: dt.datetime) -> Period: ...
    def delete(self, period: Period) -> None: ...
    def flush(self) -> None: ...
