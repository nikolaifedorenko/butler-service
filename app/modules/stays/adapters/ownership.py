"""Операции ownership в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import exists, extract, func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.permissions import has_perm, principal_permissions
from app.modules.guests.models import Guest, GuestLink
from app.modules.guests.ports.profiles import Guest as Profile

from ..domain.reservation_status import OCCUPYING
from ..ports import ownership as records
from ..queries import guest_ids_query, line_reservations
from .orm import Logistics, Occupant, Reservation


class SqlOwnership:
    def __init__(self, db: Session) -> None:
        self.db = db

    def permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self.db, principal)

    def can_edit(self, principal: Principal) -> bool:
        return has_perm(self.db, principal, "stays.edit")

    def flush(self) -> None:
        self.db.flush()

    def reservation_ids(self, employee_id: int) -> set[int]:
        q, _ln, r = line_reservations(employee_id)
        return set(self.db.scalars(q.with_only_columns(r.id).distinct()))

    def guest_ids(self, employee_id: int) -> set[int]:
        return set(self.db.scalars(guest_ids_query(employee_id)))

    def owns_reservation(self, employee_id: int, reservation_id: int) -> bool:
        q, _ln, r = line_reservations(employee_id)
        return self.db.scalar(select(exists(q.where(r.id == reservation_id)))) or False

    def owns_guest(self, employee_id: int, guest_id: int) -> bool:
        return (
            self.db.scalar(select(Guest.id).where(Guest.id == guest_id, Guest.id.in_(guest_ids_query(employee_id))))
            is not None
        )

    def owned_among(self, employee_id: int, ids: set[int]) -> set[int]:
        return set(
            self.db.scalars(select(Guest.id).where(Guest.id.in_(ids), Guest.id.in_(guest_ids_query(employee_id))))
        )

    def guest_scope(self, employee_id: int) -> object:
        return guest_ids_query(employee_id)

    def links(self, had: set[int], new: set[int]) -> Iterable[tuple[int, int, bool]]:
        return (
            (a, b, former)
            for a, b, former in self.db.execute(
                select(GuestLink.guest_a_id, GuestLink.guest_b_id, GuestLink.former).where(
                    (GuestLink.guest_a_id.in_(had) & GuestLink.guest_b_id.in_(new))
                    | (GuestLink.guest_b_id.in_(had) & GuestLink.guest_a_id.in_(new))
                )
            )
        )

    def anniversaries(self, today: dt.date, names: dict) -> Iterable[tuple[int, int]]:
        start = GuestLink.marriage_start
        pairs = self.db.execute(
            select(GuestLink.guest_a_id, GuestLink.guest_b_id)
            .where(
                GuestLink.kind == "spouse",
                GuestLink.former.is_(False),
                start < today.replace(month=1, day=1),
                extract("month", start) == today.month,
                extract("day", start) == today.day,
                or_(GuestLink.guest_a_id.in_(names), GuestLink.guest_b_id.in_(names)),
            )
            .order_by(GuestLink.id)
        )
        return ((a, b) for a, b in pairs)

    def logistics(self, led: dict, today: dt.date) -> Iterable[records.Trip]:
        return self.db.scalars(
            select(Logistics)
            .where(
                Logistics.reservation_id.in_(list(led)),
                or_(Logistics.date.is_(None), Logistics.date.in_([today, today + dt.timedelta(days=1)])),
            )
            .order_by(Logistics.date, Logistics.time)
        )

    def month(self, employee_id: int, first: dt.date, last: dt.date) -> set[int]:
        q, _ln, r = line_reservations(employee_id)
        return set(
            self.db.scalars(q.with_only_columns(r.id).distinct().where(r.check_in <= last, r.check_out > first))
        )

    def guests(
        self, employee_id: int, full: bool, needle: str | None, offset: int, limit: int
    ) -> tuple[int, list[Profile]]:
        stmt = select(Guest).where(Guest.id.in_(guest_ids_query(employee_id)))
        if needle is not None:
            stmt = stmt.where((Guest.search_text if full else Guest.name_text).contains(needle, autoescape=True))
        total = self.db.scalar(stmt.with_only_columns(func.count(Guest.id)).order_by(None)) or 0
        return total, list(
            self.db.scalars(stmt.order_by(Guest.last_name, Guest.first_name, Guest.id).offset(offset).limit(limit))
        )

    def visits(self, ids: list[int]) -> Iterable[tuple[int, int, dt.date]]:
        return (
            (gid, rid, a)
            for gid, rid, a in self.db.execute(
                select(Occupant.guest_id, Occupant.reservation_id, Occupant.date_from)
                .join(Reservation, Reservation.id == Occupant.reservation_id)
                .where(Occupant.guest_id.in_(ids), Reservation.status.in_(OCCUPYING))
            )
        )
