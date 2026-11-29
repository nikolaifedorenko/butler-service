"""Даты и состав брони внутри транзакции смены статуса."""
from __future__ import annotations

import datetime as dt
from typing import Protocol

from ..domain.reservation_document import StayOccupancy
from ..domain.reservation_status import ArrivalRoster


class StatusRosterStore(Protocol):
    def move_dates(self, reservation_id: int) -> list[dt.date]: ...
    def occupants(self, reservation_id: int) -> dict[int, StayOccupancy]: ...
    def apply(self, reservation_id: int, plan: ArrivalRoster) -> None: ...
