"""Временное право на изменения брони. Запись — под общим замком шахматки."""
from __future__ import annotations

import datetime as dt
import secrets
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.errors import Conflict, Unauthorized
from app.core.time import now

from ..adapters.orm import Reservation, ReservationEditLease

EDIT_TTL = dt.timedelta(minutes=2)


class EditLeaseConflict(Conflict):
    def __init__(self, editor: str | None = None):
        text = (f"Бронь редактирует {editor}. Карточка доступна для просмотра."
                if editor else "Время редактирования истекло. Сохраните введённый текст и откройте бронь заново.")
        super().__init__(text)
        self.editor = editor

    @property
    def detail(self) -> dict:
        return {"message": self.message, "edit_lease": True, "editor": self.editor}


def active(db: Session, reservation_ids: Iterable[int], groups: Iterable[int | None],
           *, lock: bool = False) -> list[ReservationEditLease]:
    group_ids = {group for group in groups if group is not None}
    stmt = select(ReservationEditLease).join(
        Reservation, Reservation.id == ReservationEditLease.reservation_id,
    ).where(
        ReservationEditLease.expires_at > now(),
        (Reservation.id.in_(reservation_ids) | Reservation.group_id.in_(group_ids)),
    ).order_by(Reservation.id)
    if lock:
        stmt = stmt.with_for_update(of=ReservationEditLease)
    return list(db.scalars(stmt))


def reserve(db: Session, principal: Principal, reservation: Reservation) -> str:
    session_id = principal.session_id
    if session_id is None:
        raise Unauthorized("Войдите в систему, чтобы редактировать бронь")
    leases = active(db, [reservation.id], [reservation.group_id])
    if leases:
        raise EditLeaseConflict(leases[0].editor)
    token = secrets.token_hex(16)
    lease = db.get(ReservationEditLease, reservation.id, with_for_update=True)
    if lease is None:
        lease = ReservationEditLease(reservation_id=reservation.id)
        db.add(lease)
    lease.session_id = session_id
    lease.token = token
    lease.editor = principal.name
    lease.expires_at = now() + EDIT_TTL
    return token


def _owned(lease: ReservationEditLease, principal: Principal, token: str) -> bool:
    return lease.session_id == principal.session_id and secrets.compare_digest(lease.token, token)


def guard(db: Session, principal: Principal, reservation_ids: Iterable[int], groups: Iterable[int | None],
          *, editing_id: int | None = None, token: str | None = None) -> ReservationEditLease | None:
    """Запретить запись при чужом редакторе или при утрате переданного права."""
    owner = None
    for lease in active(db, reservation_ids, groups, lock=True):
        if token is not None and lease.reservation_id == editing_id and _owned(lease, principal, token):
            owner = lease
        else:
            raise EditLeaseConflict(lease.editor)
    if token is not None and owner is None:
        raise EditLeaseConflict()
    return owner


def renew(db: Session, principal: Principal, reservation: Reservation, token: str) -> None:
    lease = guard(db, principal, [reservation.id], [reservation.group_id],
                  editing_id=reservation.id, token=token)
    if lease is None:
        raise EditLeaseConflict()
    lease.expires_at = now() + EDIT_TTL


def release(db: Session, principal: Principal, reservation_id: int, token: str) -> None:
    lease = db.get(ReservationEditLease, reservation_id, with_for_update=True)
    if lease is not None and _owned(lease, principal, token):
        db.delete(lease)
