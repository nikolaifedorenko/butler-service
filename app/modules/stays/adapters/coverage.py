"""Запросы назначений, состава гостей и истории сопровождения без собственной фиксации."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from sqlalchemy import delete, select

from ..ports import coverage as records
from ..ports.coverage import Scope
from .orm import CoverageGuest, CoverageLine, Escort, Occupant, Reservation
from .reservations import SqlReservationStore


class SqlCoverageStore(SqlReservationStore):
    def members(self, gid: int | None, statuses: Sequence[str]) -> Sequence[Reservation]:
        return self.db.scalars(select(Reservation).where(Reservation.group_id == gid,
                                                         Reservation.status.in_(statuses))).all()

    def occupant_ids(self, ids: list[int]) -> set[int]:
        return set(self.db.scalars(select(Occupant.guest_id).where(Occupant.reservation_id.in_(ids))))

    def escorts(self) -> set[int]:
        return set(self.db.scalars(select(Escort.employee_id).where(Escort.active.is_(True))))

    def line(self, line_id: int) -> CoverageLine | None:
        return self.db.get(CoverageLine, line_id)

    def lines(self, scope: Scope, days: list[dt.date] | None = None) -> Sequence[CoverageLine]:
        query = select(CoverageLine)
        if days is not None:
            query = query.where(CoverageLine.day.in_(days))
        target = (CoverageLine.reservation_id == scope.reservation_id if scope.reservation_id is not None
                  else CoverageLine.group_id == scope.group_id)
        return self.db.scalars(query.where(target)).all()

    def guests_of_lines(self, ids: list[int]) -> Sequence[CoverageGuest]:
        return self.db.scalars(select(CoverageGuest).where(CoverageGuest.coverage_id.in_(ids))).all()

    def remove_guest(self, guest: records.CoverageGuest) -> None:
        self.db.delete(guest)

    def delete_lines(self, ids: list[int]) -> None:
        if ids:
            self.db.execute(delete(CoverageGuest).where(CoverageGuest.coverage_id.in_(ids)))
            self.db.execute(delete(CoverageLine).where(CoverageLine.id.in_(ids)))
            self.db.flush()

    def add_line(self, scope: Scope, day: dt.date, employee_id: int, source: str,
                 overnight: bool, comment: str) -> CoverageLine:
        row = CoverageLine(day=day, employee_id=employee_id, reservation_id=scope.reservation_id,
                           group_id=scope.group_id, source=source, overnight=overnight, comment=comment)
        self.db.add(row)
        self.db.flush()
        self.db.add_all(CoverageGuest(coverage_id=row.id, guest_id=g) for g in sorted(scope.guest_ids))
        self.db.flush()
        return row

    def visits(self, guest_ids: set[int]) -> Sequence[Occupant]:
        return self.db.scalars(select(Occupant).where(Occupant.guest_id.in_(guest_ids))).all()

    def bookings(self, ids: set[int]) -> Sequence[Reservation]:
        return self.db.scalars(select(Reservation).where(Reservation.id.in_(ids))).all()

    def history(self, ids: list[int], groups: set[int], before: dt.date) -> Sequence[CoverageLine]:
        q = select(CoverageLine).where(CoverageLine.day < before)
        rows = list(self.db.scalars(q.where(CoverageLine.reservation_id.in_(ids))))
        if groups:
            rows.extend(self.db.scalars(q.where(CoverageLine.group_id.in_(groups))))
        return rows
