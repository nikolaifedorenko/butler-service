"""Данные прикладных сценариев настроек и учёта времени."""

from __future__ import annotations

import datetime as dt
from typing import Protocol


class Department(Protocol):
    name: str


class Employee(Protocol):
    id: int
    full_name: str
    full_name_genitive: str
    position: str
    tab_number: str
    nationality: str
    subdivision: str
    schedule_group: str
    group_color: str
    deleted_at: dt.date | None
    active: bool
    hired_at: dt.date | None
    dismissed_at: dt.date | None

    @property
    def display_name(self) -> str: ...
    @property
    def department(self) -> Department | None: ...


class Event(Protocol):
    actor_name: str
    action: str
    target: str
    ts: dt.datetime


class BlockAssignment(Protocol):
    id: int
    employee_id: int
    group: str
    start_date: dt.date
    end_date: dt.date | None
    pattern: dict


class DoublePayDay(Protocol):
    id: int
    date: dt.date
    scope: str
    note: str
    created_by: int | None
    created_at: dt.datetime


class VipDoublePay(Protocol):
    id: int
    employee_id: int
    start_date: dt.date
    end_date: dt.date
    note: str
    created_by: int | None
    created_by_name: str
    created_at: dt.datetime


class Punch(Protocol):
    id: int
    employee_id: int
    ts: dt.datetime
    kind: str
    source: str
    created_by: int | None
    note: str


class ShiftType(Protocol):
    id: int
    code: str
    name: str
    kind: str
    start_time: str
    end_time: str
    overnight: bool
    color: str
    sort_order: int
    is_working: bool
    counts_as_worked: bool
    is_default_off: bool
    active: bool
    punch_in_allowed: bool
    punch_out_allowed: bool
    doc_type: str
    archived_at: dt.date | None


class ScheduleAbsence(Protocol):
    id: int
    employee_id: int
    start_utc: dt.datetime
    end_utc: dt.datetime
    kind_id: int | None
    note: str
    doc_type: str
    created_by: int | None
    created_at: dt.datetime

    @property
    def kind(self) -> ShiftType | None: ...


class TabelDay(Protocol):
    id: int
    employee_id: int
    date: dt.date
    code: str
    plan_minutes: int
    note: str
    source: str
    updated_by: int | None
    updated_at: dt.datetime


class EngineSettingsVersion(Protocol):
    id: int
    valid_from: dt.date
    payload: dict
    note: str
    created_by_name: str
    created_at: dt.datetime


class DayModifier(Protocol):
    id: int
    name: str
    value: str
    employee_id: int | None
    group: str
    date: dt.date | None
    period_start: dt.date | None
    note: str
    created_by_name: str
    created_at: dt.datetime
