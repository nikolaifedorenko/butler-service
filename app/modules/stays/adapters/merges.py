"""Операции merges в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..ports import merges as records
from .orm import CoverageGuest, Occupant, Reservation


class SqlMergeStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def dropped(self, drop_id: int) -> list[records.Occupant]:
        return list(self.db.scalars(select(Occupant).where(Occupant.guest_id == drop_id).order_by(Occupant.id)))

    def kept(self, keep_id: int, rids: list[int]) -> list[records.Occupant]:
        return list(
            self.db.scalars(
                select(Occupant)
                .where(Occupant.guest_id == keep_id, Occupant.reservation_id.in_(rids))
                .order_by(Occupant.id)
            )
        )

    def replace(
        self, rows: list[records.Occupant], rid: int, keep_id: int, runs: list[tuple[dt.date, dt.date, str]]
    ) -> None:
        for o in rows:
            self.db.delete(o)
        self.db.add_all(
            Occupant(reservation_id=rid, guest_id=keep_id, date_from=a, date_to=b, role=role) for a, b, role in runs
        )

    def bookings(self, rids: list[int]) -> Iterable[records.Reservation]:
        return self.db.scalars(select(Reservation).where(Reservation.id.in_(rids)).order_by(Reservation.id))

    def coverage(self, keep_id: int, drop_id: int) -> int:
        lines = set(self.db.scalars(select(CoverageGuest.coverage_id).where(CoverageGuest.guest_id == drop_id)))
        if not lines:
            return 0
        both = set(
            self.db.scalars(
                select(CoverageGuest.coverage_id).where(
                    CoverageGuest.guest_id == keep_id, CoverageGuest.coverage_id.in_(lines)
                )
            )
        )
        if both:
            self.db.execute(
                delete(CoverageGuest).where(CoverageGuest.guest_id == drop_id, CoverageGuest.coverage_id.in_(both))
            )
        self.db.execute(update(CoverageGuest).where(CoverageGuest.guest_id == drop_id).values(guest_id=keep_id))
        return len(lines)

    def flush(self) -> None:
        self.db.flush()
