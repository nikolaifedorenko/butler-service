"""Данные экранов времени. Снимки не содержат ссылок на сессию и ленивых полей."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol, TypedDict

from app.core.principal import Principal

from ..domain.types.entities import Period
from .engine import EnginePorts


class EmployeeBrief(TypedDict):
    id: int
    full_name: str
    short_name: str
    position: str
    group: str
    color: str
    tab_number: str


class Contact(EmployeeBrief):
    phone: str
    telegram: str


@dataclass(frozen=True, slots=True)
class Cell:
    employee_id: int
    date: dt.date
    code: str
    plan_minutes: int
    source: str
    note: str


@dataclass(frozen=True, slots=True)
class Shift:
    id: int
    source: str
    employee_id: int
    date: dt.date
    start_utc: dt.datetime
    end_utc: dt.datetime


@dataclass(frozen=True, slots=True)
class Absence:
    employee_id: int
    start_utc: dt.datetime
    end_utc: dt.datetime
    kind_id: int | None


@dataclass(frozen=True, slots=True)
class Kind:
    color: str
    doc_type: str


type Colors = tuple[dict[tuple[str, str], Kind], dict[str, str]]


class ScreenReader(Protocol):
    def engine(self, principal: Principal, now: dt.datetime) -> EnginePorts: ...
    def permissions(self, principal: Principal) -> set[str]: ...
    def employee(self, employee_id: int) -> EmployeeBrief | None: ...
    def employees(self, first: dt.date, last: dt.date) -> list[EmployeeBrief]: ...
    def contacts(self, ids: list[int]) -> dict[str, Contact]: ...
    def cells(self, ids: list[int], period: Period) -> dict[tuple[int, dt.date], Cell]: ...
    def shifts(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> list[Shift]: ...
    def absences(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> list[Absence]: ...
    def kinds(self, absences: list[Absence]) -> dict[int, Kind]: ...
    def colors(self) -> Colors: ...
    def code_titles(self) -> dict[str, str]: ...
    def code_colors(self) -> dict[str, str]: ...
    def code_documents(self) -> dict[str, str]: ...
