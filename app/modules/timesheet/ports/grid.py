"""Контракты сетки Графика и правок в транзакции вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from app.core.principal import Principal

from ..domain.settings.types import Settings
from ..domain.types.entities import Period
from .engine import EnginePorts
from .screens import Colors
from .tabel import Assignment

DEFAULT_BASE = {
    "cycle": "2/2",
    "anchor": "2024-01-01",          # любой день в прошлом, когда Смена 1 была РАБОЧЕЙ
    # Смена 2 работает в противофазе со Сменой 1 — системное правило,
    # не настройка. Значение рабочего дня («Я 10,75»…) живёт в шаблоне сотрудника.
    "groups": {
        "Смена 1": {},
        "Смена 2": {},
        "Пятидневка": {"off_weekdays": [5, 6]},
    },
}


class PatternWorker(Protocol):
    id: int
    schedule_group: str


class PeriodSettings(Protocol):
    def settings(self, period: Period) -> Settings: ...


class ScheduleConfig(PeriodSettings, Protocol):
    def rules(self) -> dict[str, str]: ...
    def base(self) -> dict: ...
    def save(self, cycle: str, anchor: str, groups: dict) -> None: ...
    def assignment(self, employee: PatternWorker, day: dt.date) -> Assignment: ...


class Employee(PatternWorker, Protocol):
    active: bool
    full_name: str
    full_name_genitive: str
    group_color: str
    position: str
    tab_number: str
    schedule_pattern: str
    hired_at: dt.date | None
    dismissed_at: dt.date | None

    @property
    def display_name(self) -> str: ...


class Employment(Protocol):
    employee_id: int
    start_date: dt.date
    end_date: dt.date | None
    note: str


class Block(Protocol):
    employee_id: int
    start_date: dt.date
    end_date: dt.date | None
    group: str
    pattern: dict


class ShiftType(Protocol):
    id: int
    kind: str
    code: str
    name: str
    color: str
    doc_type: str
    start_time: str
    end_time: str
    overnight: bool


class Interval(Protocol):
    id: int
    employee_id: int
    start_utc: dt.datetime
    end_utc: dt.datetime
    note: str


class ScheduleShift(Interval, Protocol):
    source: str
    date: dt.date
    updated_by: int | None


class ScheduleAbsence(Interval, Protocol):
    kind_id: int | None
    created_by: int | None
    doc_type: str


class TabelDay(Protocol):
    employee_id: int
    date: dt.date
    code: str
    plan_minutes: int
    source: str
    note: str


class ScheduleStore(PeriodSettings, Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None: ...
    def permissions(self, principal: Principal) -> set[str]: ...
    def colors(self) -> Colors: ...
    def employees(self, ids: set[int] | None, for_update: bool) -> Sequence[Employee]: ...
    def periods(self, ids: list[int]) -> Sequence[Employment]: ...
    def shifts(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> Sequence[ScheduleShift]: ...
    def absences(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> Sequence[ScheduleAbsence]: ...
    def cells(self, ids: list[int], first: dt.date, last: dt.date) -> Mapping[tuple[int, dt.date], TabelDay]: ...
    def blocks(self, ids: list[int], last: dt.date) -> Sequence[Block]: ...
    def kinds(self, ids: set[int]) -> Mapping[int, ShiftType]: ...
    def engine(self, principal: Principal, at: dt.datetime) -> EnginePorts: ...
    def lock_inputs(self, employee_ids: Iterable[int]) -> None: ...
    def lock(self, employee_id: int) -> None: ...
    def employee_exists(self, employee_id: int) -> bool: ...
    def employment(self, employee_id: int) -> Callable[[dt.date], bool]: ...
    def kind(self, kind_id: int) -> ShiftType | None: ...
    def manual_shifts(self, employee_id: int, day: dt.date) -> Sequence[ScheduleShift]: ...
    def absence_owner(self, absence_id: int) -> int | None: ...
    def absence(self, absence_id: int, *, refresh: bool = False) -> ScheduleAbsence | None: ...
    def cell(self, employee_id: int, day: dt.date) -> TabelDay | None: ...
    def clear_shifts(self, employee_id: int, first: dt.date, last: dt.date) -> int: ...
    def remove_absence(self, row: ScheduleAbsence) -> None: ...
    def flush(self) -> None: ...
