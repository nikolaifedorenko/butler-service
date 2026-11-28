"""Связь с источником не заменяет проверку исходного доступа."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.errors import Forbidden, NotFound
from app.modules.guests.application.catalog import Guest
from app.modules.stays.application import mine
from app.modules.stays.application.catalog import Reservation

from ..adapters.orm import Task
from .schemas import TaskSourceIn


@dataclass
class SourceAccess:
    guests: set[int]
    reservations: set[int]
    events: set[int]

    def project(self, task: Task) -> dict | None:
        if task.source_kind == "guest" and task.source_guest_id in self.guests:
            return {"kind": "guest", "guest_id": task.source_guest_id, "reservation_id": None, "event_date": None}
        if task.source_kind == "reservation" and task.source_reservation_id in self.reservations:
            return {"kind": "reservation", "guest_id": None, "reservation_id": task.source_reservation_id,
                    "event_date": None}
        if task.source_kind == "event" and task.source_guest_id in self.events and task.source_event_date is not None:
            return {"kind": "event", "guest_id": task.source_guest_id, "reservation_id": None,
                    "event_date": task.source_event_date}
        return None


def source_access(db: Session, principal: Principal, guest_ids: set[int], reservation_ids: set[int]) -> SourceAccess:
    perms = principal.gate_permissions
    employee = principal.employee
    if "stays.guests" in perms:
        guests = events = guest_ids
    else:
        own = (mine.owned_among(db, employee.id, guest_ids)
               if employee is not None and perms & {"stays.mine", "stays.mine_guest_edit"} else set())
        guests = own
        events = own if "stays.mine" in perms else set()
    # Прямая ссылка открывает карточку на шахматке, где требуется stays.view.
    reservations = reservation_ids if "stays.view" in perms else set()
    return SourceAccess(guests, reservations, events)


def for_tasks(db: Session, principal: Principal, tasks: Iterable[Task]) -> SourceAccess:
    guest_ids, reservation_ids = set(), set()
    for task in tasks:
        if task.source_guest_id is not None:
            guest_ids.add(task.source_guest_id)
        if task.source_reservation_id is not None:
            reservation_ids.add(task.source_reservation_id)
    return source_access(db, principal, guest_ids, reservation_ids)


def validate_source(db: Session, principal: Principal, source: TaskSourceIn) -> None:
    if source.reservation_id is not None:
        rid = source.reservation_id
        if rid not in source_access(db, principal, set(), {rid}).reservations:
            raise Forbidden("Нет доступа к брони")
        if db.scalar(select(Reservation.id).where(Reservation.id == rid).with_for_update(read=True, key_share=True)) is None:
            raise NotFound("Бронь не найдена")
    else:
        gid = source.guest_id
        assert gid is not None
        scope = source_access(db, principal, {gid}, set())
        if gid not in (scope.events if source.kind == "event" else scope.guests):
            raise Forbidden("Нет доступа к гостю")
        if db.scalar(select(Guest.id).where(Guest.id == gid).with_for_update(read=True, key_share=True)) is None:
            raise NotFound("Гость не найден")
