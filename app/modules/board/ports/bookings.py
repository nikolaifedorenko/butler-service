"""Пакетные запросы списка броней и его выгрузки."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal, Protocol

from .placement import Guest, Label, Placement, PlacementReader, Reservation

type Mode = Literal["stay", "check_in", "check_out", "created"]


@dataclass(frozen=True)
class CoverageLine:
    reservation_id: int | None
    group_id: int | None
    day: dt.date
    employee_id: int
    name: str


class BookingReader[Fund, State, Search](PlacementReader[Fund, State], Protocol):
    def candidates(self, first: dt.date, last: dt.date, mode: Mode, statuses: tuple[str, ...],
                   label_ids: tuple[int, ...], search: Search | None) -> list[tuple[Reservation, Label | None]]: ...
    def placement(self, ids: list[int], search: Search | None) -> tuple[Placement, dict[int, Guest]]: ...
    def lines(self, ids: list[int], groups: set[int]) -> list[CoverageLine]: ...
    def required(self, first: dt.date, last: dt.date) -> dict[dt.date, set[int]]: ...
