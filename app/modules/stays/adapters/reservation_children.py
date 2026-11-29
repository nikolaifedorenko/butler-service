"""Запись связанных строк брони в текущей транзакции."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..domain.reservation_document import ReservationChildren
from .orm import Companion, Logistics, Move, Occupant


def replace_children(db: Session, reservation_id: int, doc: ReservationChildren) -> None:
    db.execute(delete(Move).where(Move.reservation_id == reservation_id))
    db.add_all(Move(reservation_id=reservation_id, move_date=m["move_date"], category_id=m["category_id"])
               for m in doc["moves"])
    db.execute(delete(Companion).where(Companion.reservation_id == reservation_id))
    db.add_all(Companion(reservation_id=reservation_id, kind=c["kind"], description=c["description"])
               for c in doc["companions"])
    db.execute(delete(Logistics).where(Logistics.reservation_id == reservation_id))
    db.add_all(Logistics(reservation_id=reservation_id, kind=lg["kind"], date=lg.get("date"), time=lg.get("time", ""),
                         description=lg.get("description", "")) for lg in doc["logistics"])

    # Сохраняем id строк проживания для истории и журнала.
    existing = {o.id: o for o in db.scalars(select(Occupant).where(Occupant.reservation_id == reservation_id))}
    keep = set()
    for occupant in doc["occupants"]:
        occupant_id = occupant.get("id")
        row = existing.get(occupant_id) if occupant_id else None
        if row is None:
            row = Occupant(reservation_id=reservation_id)
            db.add(row)
        else:
            keep.add(row.id)
        row.guest_id = occupant["guest_id"]
        row.date_from = occupant["date_from"]
        row.date_to = occupant["date_to"]
        row.role = occupant["role"]
    gone = existing.keys() - keep
    if gone:
        db.execute(delete(Occupant).where(Occupant.id.in_(gone)))
    db.flush()
