"""SQL для переездов группы и закреплений в текущей транзакции брони."""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..domain.reservation_placement import PinChanges
from ..ports import reservations as records
from .orm import Assignment, Move, Reservation


def other_group_bookings(db: Session, group_id: int | None, reservation_id: int | None) -> list[Reservation]:
    if group_id is None:
        return []
    return list(db.scalars(select(Reservation).where(
        Reservation.group_id == group_id, Reservation.id != (reservation_id or 0),
    )))


def sync_group_moves(db: Session, members: Sequence[records.Reservation], category_id: int,
                     moves: list[tuple[dt.date, int]]) -> set[int]:
    """Применить отсортированные переезды и вернуть ID броней с новой версией."""
    current: dict[int, list[tuple[dt.date, int]]] = {
        member.id: [] for member in members if member.category_id == category_id
    }
    if current:
        stored = db.execute(select(Move.reservation_id, Move.move_date, Move.category_id)
                            .where(Move.reservation_id.in_(current))
                            .order_by(Move.move_date, Move.category_id))
        for rid, move_date, category in stored:
            current[rid].append((move_date, category))
    changed = [member for member in members if current.get(member.id) != moves]
    changed_ids = {member.id for member in changed}
    if changed_ids:
        db.execute(delete(Move).where(Move.reservation_id.in_(changed_ids)))
        for member in changed:
            member.category_id = category_id
            member.version += 1
            db.add_all(Move(reservation_id=member.id, move_date=day, category_id=category)
                       for day, category in moves)
    db.flush()
    return changed_ids


def load_pin_rows(db: Session, reservation_ids: Sequence[int]) -> list[Assignment]:
    return list(db.scalars(select(Assignment).where(Assignment.reservation_id.in_(reservation_ids))))


def apply_pin_changes(db: Session, reservation_id: int, parts: Mapping[int, records.Assignment],
                      changes: PinChanges) -> None:
    for index in changes.clear_ids:
        parts[index].pinned = False
    for index, unit_id in changes.assignments:
        part = parts.get(index)
        if part is None:
            part = Assignment(reservation_id=reservation_id, seg_index=index)
            db.add(part)
        part.unit_id, part.pinned, part.pin_unit_id = unit_id, True, None
