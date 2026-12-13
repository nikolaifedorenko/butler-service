"""Пакетное чтение табло. Даты локальные, ночь выезда — предыдущая.
Контекст живёт один запрос. В нём нет операций записи или ленивого чтения из БД.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol, TypedDict


@dataclass(frozen=True)
class DayFilters:
    group_ids: tuple[int, ...] = ()
    category_ids: tuple[int, ...] = ()
    flag_ids: tuple[int, ...] = ()
    kind_ids: tuple[int, ...] = ()
    floor: str | None = None
    escorted_only: bool = False
    special: bool = False
    vip_code_ids: tuple[int, ...] = ()
    employee_id: int | None = None
    q: str = ""


@dataclass(frozen=True)
class Booking:
    id: int
    number: str
    status: str
    check_in: dt.date
    check_out: dt.date
    early: bool
    late: bool
    vip_code_id: int | None
    vip_code: str


@dataclass(frozen=True)
class Guest:
    id: int
    name: str
    role: str
    special: bool
    allergy: str


@dataclass(frozen=True)
class Stay:
    reservation_id: int
    guest_ids: tuple[int, ...]
    required: bool
    declined: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Cover:
    by_guest: dict[tuple[int, int], tuple[int, ...]]
    uncovered: set[int]
    replacements: set[int]


@dataclass(frozen=True)
class NoShow:
    id: int
    number: str
    status: str
    category_id: int


@dataclass(frozen=True)
class OutOfOrder:
    id: int
    unit_id: int
    reason: str
    start: dt.date
    end: dt.date
    start_half: str
    end_half: str
    version: int


class Companion(TypedDict):
    kind: str
    description: str


class Logistics(Companion):
    time: str


type Known = dict[int, set[int]]


class DayContext(Protocol):
    def bookings(self) -> list[Booking]: ...
    def stays_on(self, night: dt.date) -> dict[int, Stay]: ...
    def guests_of(self, rid: int, night: dt.date) -> list[Guest]: ...
    def guest_name(self, gid: int) -> str: ...
    def name(self, employee_id: int) -> str: ...
    def unit_of(self, rid: int, night: dt.date) -> tuple[int | None, int]: ...
    def unit_label(self, unit_id: int | None, night: dt.date) -> str: ...
    def matches_fund(self, night: dt.date, unit_id: int | None, category_id: int | None) -> bool: ...
    def matches_search(self, rid: int, guests: list[Guest], label: str) -> bool: ...
    def cover(self, night: dt.date) -> Cover: ...
    def candidates(self, rid: int, known: Known) -> list[dict[str, str | float | int | bool]]: ...


class DayReader(Protocol):
    def context(self, prev: dt.date, day: dt.date, filters: DayFilters, *, names: bool, full: bool) -> DayContext: ...
    def no_shows(self, day: dt.date) -> list[NoShow]: ...
    def logistics(self, ids: list[int], day: dt.date) -> dict[int, list[Logistics]]: ...
    def companions(self, ids: list[int]) -> dict[int, list[Companion]]: ...
    def known(self, guest_ids: set[int], day: dt.date) -> Known: ...
    def relatives(self, present: set[int]) -> dict[int, list[tuple[int, str]]]: ...
    def out_of_order(self, day: dt.date) -> list[OutOfOrder]: ...
