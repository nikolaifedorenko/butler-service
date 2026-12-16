"""Запросы бронирования, включая предпросмотр, на одной сессии без собственных фиксаций."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.external import ExternalRef, external_of, set_external
from app.core.external_orm import find_external
from app.modules.fund.application.locking import lock_module
from app.modules.guests.application.guests import short_name
from app.modules.guests.models import Guest

from ..domain.reservation_document import ReservationDocument
from ..domain.reservation_placement import PinChanges
from ..ports import reservations as records
from .orm import Assignment, Companion, Label, Logistics, Move, Occupant, Reservation, StayGroup
from .reservation_children import replace_children
from .reservation_placement import apply_pin_changes, load_pin_rows, other_group_bookings, sync_group_moves


class SqlReservationStore:
    def __init__(self, db: Session, invalidate: Callable[[], None]) -> None:
        self.db = db
        self._invalidate = invalidate

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def lock(self) -> None:
        lock_module(self.db)

    def invalidate_allocation(self) -> None:
        self._invalidate()

    def flush(self) -> None:
        self.db.flush()

    def reservation_ids(self) -> frozenset[int]:
        return frozenset(self.db.scalars(select(Reservation.id)))

    def numbers(self) -> dict[int, str]:
        return dict(self.db.execute(select(Reservation.id, Reservation.number)).all())

    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None:
        audit(self.db, principal, action, target, payload)

    def get(self, rid: int) -> Reservation | None:
        return self.db.get(Reservation, rid)

    def new(self, status: str) -> Reservation:
        return Reservation(status=status, version=0)

    def add(self, row: records.Reservation) -> None:
        self.db.add(row)

    def all_bookings(self) -> Sequence[Reservation]:
        return self.db.scalars(select(Reservation)).all()

    def external(self, row: records.Reservation) -> dict | None:
        return external_of(cast(Reservation, row))

    def find_external(self, ref: ExternalRef) -> Reservation | None:
        return find_external(self.db, Reservation, ref)

    def set_external(self, row: records.Reservation, ref: ExternalRef) -> None:
        set_external(cast(Reservation, row), ref)

    def label_exists(self, lid: int) -> bool:
        return self.db.get(Label, lid) is not None

    def group_exists(self, gid: int) -> bool:
        return self.db.get(StayGroup, gid) is not None

    def guest_ids(self, ids: set[int]) -> set[int]:
        return set(self.db.scalars(select(Guest.id).where(Guest.id.in_(ids))))

    def guest_code(self, gid: int) -> int | None:
        guest = self.db.get(Guest, gid)
        return guest.vip_code_id if guest is not None else None

    def guests(self, ids: set[int]) -> dict[int, records.GuestSummary]:
        return {g.id: records.GuestSummary(short_name(g), bool(g.special), g.vip_code_id)
                for g in self.db.scalars(select(Guest).where(Guest.id.in_(ids)))}

    def vip_code_in_use(self, code_id: int) -> bool:
        return self.db.scalar(select(Reservation.id).where(Reservation.vip_code_id == code_id).limit(1)) is not None

    def moves(self, rid: int) -> list[tuple[dt.date, int]]:
        return sorted((m.move_date, m.category_id) for m in self.db.scalars(select(Move).where(Move.reservation_id == rid)))

    def assignments(self, rid: int, *, ordered: bool) -> Sequence[Assignment]:
        query = select(Assignment).where(Assignment.reservation_id == rid)
        return self.db.scalars(query.order_by(Assignment.seg_index) if ordered else query).all()

    def occupants(self, rid: int, *, by_date: bool) -> Sequence[Occupant]:
        query = select(Occupant).where(Occupant.reservation_id == rid)
        order = (Occupant.date_from, Occupant.id) if by_date else (Occupant.id,)
        return self.db.scalars(query.order_by(*order)).all()

    def occupants_of(self, ids: list[int]) -> Sequence[Occupant]:
        return self.db.scalars(select(Occupant).where(Occupant.reservation_id.in_(ids))).all()

    def companions(self, rid: int) -> Sequence[Companion]:
        return self.db.scalars(select(Companion).where(Companion.reservation_id == rid).order_by(Companion.id)).all()

    def logistics(self, rid: int) -> Sequence[Logistics]:
        return self.db.scalars(select(Logistics).where(Logistics.reservation_id == rid)
                               .order_by(Logistics.date, Logistics.id)).all()

    def main_candidates(self, gid: int, today: dt.date) -> Sequence[Reservation]:
        return self.db.scalars(select(Reservation).join(Occupant, Occupant.reservation_id == Reservation.id).where(
            Occupant.guest_id == gid, Occupant.role == "main", Reservation.check_out > today)
            .order_by(Reservation.id).distinct()).all()

    def overlapping(self, row: records.Reservation, statuses: Sequence[str]) -> Sequence[Reservation]:
        return self.db.scalars(select(Reservation).where(
            Reservation.id != row.id, Reservation.category_id == row.category_id, Reservation.status.in_(statuses),
            Reservation.check_in < row.check_out, Reservation.check_out > row.check_in)
            .order_by(Reservation.check_in, Reservation.id)).all()

    def mains(self, ids: list[int]) -> Sequence[Occupant]:
        return self.db.scalars(select(Occupant).where(Occupant.reservation_id.in_(ids), Occupant.role == "main")
                               .order_by(Occupant.date_from)).all()

    def others(self, group_id: int | None, rid: int | None) -> list[records.Reservation]:
        return list(other_group_bookings(self.db, group_id, rid))

    def replace_children(self, rid: int, doc: ReservationDocument) -> None:
        replace_children(self.db, rid, doc)

    def sync_moves(self, members: Sequence[records.Reservation], category_id: int,
                   moves: list[tuple[dt.date, int]]) -> set[int]:
        return sync_group_moves(self.db, members, category_id, moves)

    def pin_rows(self, ids: list[int]) -> Sequence[Assignment]:
        return load_pin_rows(self.db, ids)

    def apply_pins(self, rid: int, parts: Mapping[int, records.Assignment], plan: PinChanges) -> None:
        apply_pin_changes(self.db, rid, parts, plan)
