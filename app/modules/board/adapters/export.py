"""Пакетное чтение и аудит выгрузок шахматки на текущей сессии запроса."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.permissions import principal_permissions
from app.modules.stays.application.catalog import Logistics, Reservation
from app.modules.stays.application.context import load_context

from ..ports import placement
from ..ports.export import Details
from ..ports.views import Trip
from .placement import reservation
from .views import SqlViewReader


@dataclass
class SqlExportReader:
    _db: Session
    board: SqlViewReader

    def reservations(self, ids: list[int]) -> dict[int, placement.Reservation]:
        rows = self._db.scalars(select(Reservation).where(Reservation.id.in_(ids)))
        return {r.id: reservation(r, None) for r in rows}

    def details(self, ids: list[int], first: dt.date, last: dt.date) -> Details:
        ctx = load_context(self._db, first, last, None, fund_window_only=True)
        assignments = [(d, rid, ctx.name(e)) for d in ctx.days()
                       for (rid, _), emps in ctx.cover(d).by_guest.items() for e in emps]
        occupants = {rid: sorted({ctx.guest_name(o.guest_id) for o in ctx.occ.get(rid, [])}) for rid in ids}
        rows = self._db.scalars(select(Logistics).where(Logistics.reservation_id.in_(ids),
                                or_(Logistics.date.is_(None), Logistics.date.between(first, last))))
        return Details(assignments, occupants, [Trip(lg.reservation_id, lg.kind, lg.date, lg.time, lg.description)
                                                for lg in rows])

    def no_shows(self, first: dt.date, last: dt.date) -> list[dt.date]:
        return list(self._db.scalars(select(Reservation.check_in).where(Reservation.status == "no_show",
                                    Reservation.check_in >= first, Reservation.check_in <= last)))


@dataclass
class SqlExportOperation[Reader]:
    _db: Session
    reader: Reader

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self._db)

    def permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self._db, principal)

    def record(self, principal: Principal, target: str, payload: dict[str, object]) -> None:
        audit(self._db, principal, "stays_export", target, payload)
