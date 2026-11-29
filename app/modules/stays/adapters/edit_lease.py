"""Хранение блокировок редактирования в PostgreSQL."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..domain.edit_lease import EditLease
from .orm import Reservation, ReservationEditLease


class SqlEditLeaseStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def active(self, reservation_ids: Iterable[int], group_ids: Iterable[int | None],
               instant: dt.datetime, *, lock: bool = False) -> list[EditLease]:
        groups = {group for group in group_ids if group is not None}
        lease = ReservationEditLease
        stmt = select(lease.reservation_id, lease.session_id, lease.token, lease.editor).join(
            Reservation, Reservation.id == lease.reservation_id,
        ).where(
            lease.expires_at > instant,
            (Reservation.id.in_(reservation_ids) | Reservation.group_id.in_(groups)),
        ).order_by(Reservation.id)
        if lock:
            stmt = stmt.with_for_update(of=lease)
        return [EditLease(rid, session_id, token, editor)
                for rid, session_id, token, editor in self.db.execute(stmt)]

    def get_locked(self, reservation_id: int) -> EditLease | None:
        row = self.db.get(ReservationEditLease, reservation_id, with_for_update=True)
        if row is None:
            return None
        return EditLease(row.reservation_id, row.session_id, row.token, row.editor)

    def save(self, lease: EditLease, deadline: Callable[[], dt.datetime]) -> None:
        row = self.db.get(ReservationEditLease, lease.reservation_id, with_for_update=True)
        if row is None:
            row = ReservationEditLease(reservation_id=lease.reservation_id)
            self.db.add(row)
        row.session_id = lease.session_id
        row.token = lease.token
        row.editor = lease.editor
        row.expires_at = deadline()

    def extend(self, reservation_id: int, expires_at: dt.datetime) -> None:
        self.db.execute(update(ReservationEditLease).where(
            ReservationEditLease.reservation_id == reservation_id,
        ).values(expires_at=expires_at))

    def remove(self, reservation_id: int) -> None:
        self.db.execute(delete(ReservationEditLease).where(
            ReservationEditLease.reservation_id == reservation_id,
        ))
