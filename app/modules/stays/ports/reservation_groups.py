"""Брони и запись группы в транзакции совместного проживания."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol


class GroupStore[Booking](Protocol):
    def bookings(self, reservation_ids: Sequence[int]) -> Mapping[int, Booking]:
        """Найденные брони по ID. Порядок результата не определён."""
        ...

    def create(self, title: str) -> int:
        """Создать группу в текущей транзакции и вернуть её ID."""
        ...
