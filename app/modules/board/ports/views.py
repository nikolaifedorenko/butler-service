"""Данные шахматки и карточки брони. Даты ночей местные, период включает обе границы."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from app.core.principal import Principal

from .day import OutOfOrder
from .placement import Guest, Label, Occupant, PlacementReader, Reservation, Visibility


@dataclass
class Stays[Piece]:
    res: list[Reservation]
    asg: dict[tuple[int, int], int | None]
    occ: dict[int, list[Occupant]]
    bounds: dict[int, tuple[int, int]]
    parts: dict[int, list[Piece]]
    guests: dict[int, Guest]
    labels: dict[int, Label]
    on_duty: dict[int, list[str]]


@dataclass(frozen=True)
class Line:
    id: int
    employee_id: int
    overnight: bool


@dataclass(frozen=True)
class Warning:
    kind: str
    employee_id: int | None
    reservation_id: int | None
    text: str


@dataclass
class Night:
    day: dt.date
    by_guest: dict[int, tuple[int, ...]]
    lines: list[Line]
    warnings: list[Warning]


@dataclass
class Card[Fund]:
    reservation: Reservation
    moves: list[tuple[dt.date, int]]
    assignments: dict[int, int | None]
    fund: Fund
    occupants: list[Occupant]
    guests: dict[int, Guest]
    label: Label | None
    relatives: dict[int, list[dict]]
    vip_code: dict | None
    escort: dict
    nights: list[Night] | None
    staff: dict[int, str]


@dataclass(frozen=True)
class Trip:
    reservation_id: int
    kind: str
    date: dt.date | None
    time: str
    description: str


type Score = Callable[[int, tuple[int, ...], frozenset[int]], int]


class ViewReader[Fund, State, Search, Piece](PlacementReader[Fund, State], Protocol):
    def required_level(self, principal: Principal) -> Visibility: ...
    def mine(self, principal: Principal) -> set[int] | None: ...
    def history(self, rid: int, level: Visibility) -> list[dict]: ...
    def fund(self, first: dt.date, last: dt.date) -> Fund: ...
    def stays(self, first: dt.date, last: dt.date, fund: Fund, *, window_only: bool, names: bool,
              search: Search | None, on_day: dt.date | None) -> Stays[Piece]: ...
    def flags(self, ids: tuple[int, ...]) -> dict[int, str]: ...
    def holds(self, first: dt.date, last: dt.date) -> list[OutOfOrder]: ...
    def block_titles(self, ids: set[int]) -> dict[int, str]: ...
    def past_blocks(self, first: dt.date, stop: dt.date) -> dict[tuple[int, dt.date], int]: ...
    def card(self, rid: int, *, relatives: bool) -> Card[Fund] | None: ...
    def preference_score(self, rid: int) -> Score | None: ...
    def assignments(self, rid: int) -> list[tuple[int | None, int | None]]: ...
    def companions(self, rid: int) -> list[dict[str, str]]: ...
    def trips(self, rid: int) -> list[Trip]: ...
