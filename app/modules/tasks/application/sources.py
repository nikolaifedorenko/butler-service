"""Связь с источником не заменяет проверку исходного доступа."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.core.errors import Forbidden, NotFound
from app.core.principal import Principal

from ..ports.store import SourceStore, StayLink, TaskData
from .schemas import TaskSourceIn


@dataclass
class SourceAccess:
    guests: set[int]
    reservations: set[int]
    events: set[int]

    def project(self, task: TaskData) -> dict | None:
        if task.source_kind == "guest" and task.source_guest_id in self.guests:
            return {"kind": "guest", "guest_id": task.source_guest_id, "reservation_id": None, "event_date": None}
        if task.source_kind == "reservation" and task.source_reservation_id in self.reservations:
            return {"kind": "reservation", "guest_id": None, "reservation_id": task.source_reservation_id,
                    "event_date": None}
        if task.source_kind == "event" and task.source_guest_id in self.events and task.source_event_date is not None:
            return {"kind": "event", "guest_id": task.source_guest_id, "reservation_id": None,
                    "event_date": task.source_event_date}
        return None


def source_access(store: SourceStore, principal: Principal, guest_ids: set[int], reservation_ids: set[int]) -> SourceAccess:
    perms = principal.gate_permissions
    employee = principal.employee
    if "stays.guests" in perms:
        guests = events = guest_ids
    else:
        own = (store.owned_among(employee.id, guest_ids)
               if employee is not None and perms & {"stays.mine", "stays.mine_guest_edit"} else set())
        guests = own
        events = own if "stays.mine" in perms else set()
    # Прямая ссылка открывает карточку на шахматке, где требуется stays.view.
    reservations = reservation_ids if "stays.view" in perms else set()
    return SourceAccess(guests, reservations, events)


def for_tasks(store: SourceStore, principal: Principal, tasks: Iterable[TaskData]) -> SourceAccess:
    guest_ids, reservation_ids = set(), set()
    for task in tasks:
        if task.source_guest_id is not None:
            guest_ids.add(task.source_guest_id)
        if task.source_reservation_id is not None:
            reservation_ids.add(task.source_reservation_id)
    return source_access(store, principal, guest_ids, reservation_ids)


def validate_source(store: SourceStore, principal: Principal, source: TaskSourceIn) -> None:
    # Замена фонда должна увидеть новую связь в предпросмотре или удалить источник до проверки.
    store.lock_fund()
    if source.reservation_id is not None:
        rid = source.reservation_id
        if rid not in source_access(store, principal, set(), {rid}).reservations:
            raise Forbidden("Нет доступа к брони")
        if not store.lock_reservation(rid):
            raise NotFound("Бронь не найдена")
    else:
        gid = source.guest_id
        assert gid is not None
        scope = source_access(store, principal, {gid}, set())
        if gid not in (scope.events if source.kind == "event" else scope.guests):
            raise Forbidden("Нет доступа к гостю")
        if not store.lock_guest(gid):
            raise NotFound("Гость не найден")


def stay_links(store: SourceStore) -> Iterable[StayLink]:
    """ID задач и связанных записей для копии перед заменой фонда."""
    return store.stay_links()


def repoint_guest_sources(store: SourceStore, keep_id: int, drop_id: int) -> int:
    """Перенести источники задач с дубля на оставляемого гостя при объединении карточек."""
    return store.repoint_guest_sources(keep_id, drop_id)
