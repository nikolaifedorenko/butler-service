"""Контракт occupancy в пределах одной транзакции."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Protocol

from ..domain.types import Line
from .reservations import Assignment, Occupant, Reservation


class Move(Protocol):
    reservation_id: int
    move_date: dt.date
    category_id: int


class Occupancy(Protocol):
    def lines(self, first: dt.date, last: dt.date, targets: tuple[set[int], set[int]] | None) -> list[Line]: ...
    def reservations(
        self, first: dt.date, last: dt.date, scope_guest_ids: set[int] | None
    ) -> dict[int, Reservation]: ...
    def moves(self, rids: list[int]) -> Iterable[Move]: ...
    def assignments(self, rids: list[int]) -> Iterable[Assignment]: ...
    def occupants(self, rids: list[int]) -> Iterable[Occupant]: ...
    def active_staff(self) -> dict[int, str]: ...
    def escorts(self) -> list[int]: ...
    def staff(self, people: set[int]) -> dict[int, str]: ...
