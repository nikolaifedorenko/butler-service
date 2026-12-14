"""Чтение журнала, размещения и покрытия группами идентификаторов."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditLog
from app.modules.fund.application.fund_versions import fund_for_stays
from app.modules.guests.application.catalog import Guest
from app.modules.guests.application.guests import short_name
from app.modules.people.application.catalog import Employee

from ..ports.guest_reads import AuditEntry, Booking, Butler, Coverage, Visit
from .orm import Assignment, CoverageGuest, CoverageLine, Occupant, Reservation


class SqlGuestHistory:
    def __init__(self, db: Session) -> None:
        self.db = db

    def audit(self, rid: int) -> list[AuditEntry]:
        rows = self.db.scalars(select(AuditLog).where(AuditLog.target == f"reservation:{rid}")
                               .order_by(AuditLog.id.desc()))
        return [AuditEntry(a.ts, a.actor_name, a.action, a.payload.get("diff", {})) for a in rows]

    def names(self, ids: set[int]) -> dict[int, str]:
        return {g.id: short_name(g) for g in self.db.scalars(select(Guest).where(Guest.id.in_(ids)))}

    def visits(self, gid: int) -> list[Visit]:
        return [Visit(o.id, o.reservation_id, o.date_from, o.date_to, o.role)
                for o in self.db.scalars(select(Occupant).where(Occupant.guest_id == gid))]

    def bookings(self, ids: set[int], statuses: tuple[str, ...] | None = None) -> dict[int, Booking]:
        stmt = select(Reservation).where(Reservation.id.in_(ids))
        if statuses is not None:
            stmt = stmt.where(Reservation.status.in_(statuses))
        return {r.id: Booking(r.id, r.number, r.status, r.group_id) for r in self.db.scalars(stmt)}

    def assignments(self, ids: set[int]) -> list[tuple[int, int | None]]:
        stmt = select(Assignment).where(Assignment.reservation_id.in_(ids)).order_by(Assignment.seg_index)
        return [(a.reservation_id, a.unit_id) for a in self.db.scalars(stmt)]

    def unit_labels(self, first: dt.date, last: dt.date) -> Callable[[int, dt.date], str | None]:
        fund = fund_for_stays(self.db, first, last)

        def label(uid: int, day: dt.date) -> str | None:
            unit = fund.unit(uid, day)
            return unit.label if unit is not None else None

        return label

    def coverage(self, ids: set[int], groups: set[int]) -> list[Coverage]:
        stmt = select(CoverageLine)
        rows = list(self.db.scalars(stmt.where(CoverageLine.reservation_id.in_(ids))))
        if groups:
            rows.extend(self.db.scalars(stmt.where(CoverageLine.group_id.in_(groups))))
        return [Coverage(r.id, r.day, r.employee_id, r.reservation_id, r.group_id) for r in rows]

    def picks(self, ids: set[int]) -> list[tuple[int, int]]:
        stmt = select(CoverageGuest).where(CoverageGuest.coverage_id.in_(ids))
        return [(row.coverage_id, row.guest_id) for row in self.db.scalars(stmt)]

    def staff(self, ids: set[int]) -> dict[int, Butler]:
        return {e.id: Butler(e.id, e.full_name, e.short_name)
                for e in self.db.scalars(select(Employee).where(Employee.id.in_(ids)))}
