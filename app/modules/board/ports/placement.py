"""Значения, общие для чтения списка броней, шахматки и карточки брони."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal, Protocol

from app.core.principal import Principal

type Visibility = Literal["occupancy", "names", "full"]


@dataclass(frozen=True)
class Reservation:
    id: int
    number: str
    status: str
    check_in: dt.date
    check_out: dt.date
    early: bool
    late: bool
    category_id: int
    paid_category_id: int | None
    label_id: int | None
    group_id: int | None
    vip_code_id: int | None
    escort_mode: str
    created_at: dt.datetime
    version: int
    customer: str
    note: str
    fields: dict
    matched: bool


@dataclass(frozen=True)
class Label:
    title: str
    color: str


@dataclass(frozen=True)
class Guest:
    last_name: str
    short: str
    special: bool
    matched: bool


@dataclass(frozen=True)
class Occupant:
    guest_id: int
    role: str
    date_from: dt.date
    date_to: dt.date


@dataclass
class Placement:
    moves: dict[int, list[tuple[dt.date, int]]]
    assignments: dict[tuple[int, int], int | None]
    starts: dict[int, list[int]]
    occupants: dict[int, list[Occupant]]


class PlacementReader[Fund, State](Protocol):
    def level(self, principal: Principal) -> Visibility | None: ...
    def fund_for_stays(self, first: dt.date, last: dt.date) -> Fund: ...
    def state(self) -> State: ...
    def codes(self, ids: set[int]) -> dict[int, str]: ...
