"""Операции occupancy в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import Integer, any_, literal, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from app.modules.people.application.catalog import Employee

from ..domain.reservation_status import OCCUPYING
from ..domain.types import Line
from ..ports import occupancy as records
from .orm import Assignment, CoverageGuest, CoverageLine, Escort, Move, Occupant, Reservation


class SqlOccupancy:
    def __init__(self, db: Session) -> None:
        self.db = db

    def lines(self, first: dt.date, last: dt.date, targets: tuple[set[int], set[int]] | None) -> list[Line]:
        query = select(CoverageLine).where(CoverageLine.day >= first, CoverageLine.day <= last)
        if targets is not None:
            reservations, groups = targets
            if not reservations:
                return []
            query = query.where(or_(CoverageLine.reservation_id.in_(reservations), CoverageLine.group_id.in_(groups)))
        rows = list(self.db.scalars(query))
        picked: dict[int, set[int]] = {r.id: set() for r in rows}
        if rows:
            for cg in self.db.scalars(select(CoverageGuest).where(CoverageGuest.coverage_id.in_(list(picked)))):
                picked[cg.coverage_id].add(cg.guest_id)
        return [
            Line(
                r.id,
                r.day,
                r.employee_id,
                r.reservation_id,
                r.group_id,
                frozenset(picked[r.id]),
                r.source,
                r.overnight,
            )
            for r in rows
        ]

    def reservations(
        self, first: dt.date, last: dt.date, scope_guest_ids: set[int] | None
    ) -> dict[int, records.Reservation]:
        query = (
            select(Reservation)
            .where(
                Reservation.status.in_(OCCUPYING),
                Reservation.check_in <= last,
                Reservation.check_out > first,
            )
            .order_by(Reservation.id)
        )
        if scope_guest_ids is not None:
            # Один параметр-массив, чтобы число гостей не ограничивалось числом SQL-параметров.
            guest_ids = literal(sorted(scope_guest_ids), type_=ARRAY(Integer))
            query = query.where(
                Reservation.id.in_(
                    select(Occupant.reservation_id).where(
                        Occupant.guest_id == any_(guest_ids),
                        Occupant.date_from <= last,
                        Occupant.date_to > first,
                    )
                )
            )
        return {r.id: r for r in self.db.scalars(query)}

    def moves(self, rids: list[int]) -> Iterable[records.Move]:
        return self.db.scalars(select(Move).where(Move.reservation_id.in_(rids)))

    def assignments(self, rids: list[int]) -> Iterable[records.Assignment]:
        return self.db.scalars(select(Assignment).where(Assignment.reservation_id.in_(rids)))

    def occupants(self, rids: list[int]) -> Iterable[records.Occupant]:
        return self.db.scalars(select(Occupant).where(Occupant.reservation_id.in_(rids)))

    def active_staff(self) -> dict[int, str]:
        return dict(self.db.execute(select(Employee.id, Employee.full_name).where(Employee.active.is_(True))).all())

    def escorts(self) -> list[int]:
        return [e.employee_id for e in self.db.scalars(select(Escort).where(Escort.active.is_(True)))]

    def staff(self, people: set[int]) -> dict[int, str]:
        return {
            e.id: e.short_name or e.full_name
            for e in self.db.scalars(select(Employee).where(Employee.id.in_(people)))
        }
