"""Хранилище групп совместного проживания на PostgreSQL."""
from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from .orm import Reservation, StayGroup


class SqlGroupStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def bookings(self, reservation_ids: Sequence[int]) -> dict[int, Reservation]:
        rows = self.db.scalars(select(Reservation).where(Reservation.id.in_(reservation_ids)))
        return {row.id: row for row in rows}

    def create(self, title: str) -> int:
        group = StayGroup(title=title)
        self.db.add(group)
        self.db.flush()
        return group.id
