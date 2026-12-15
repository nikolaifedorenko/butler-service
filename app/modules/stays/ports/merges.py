"""Контракт merges в пределах одной транзакции."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Protocol

from .reservations import Occupant, Reservation


class MergeStore(Protocol):
    def dropped(self, drop_id: int) -> list[Occupant]: ...
    def kept(self, keep_id: int, rids: list[int]) -> list[Occupant]: ...
    def replace(
        self, rows: list[Occupant], rid: int, keep_id: int, runs: list[tuple[dt.date, dt.date, str]]
    ) -> None: ...
    def bookings(self, rids: list[int]) -> Iterable[Reservation]: ...
    def coverage(self, keep_id: int, drop_id: int) -> int: ...
    def flush(self) -> None: ...
