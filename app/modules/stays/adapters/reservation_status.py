"""Чтение и запись состава брони при позднем заезде."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..domain.reservation_document import StayOccupancy
from ..domain.reservation_status import ArrivalRoster
from .orm import Move, Occupant


class SqlStatusRosterStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def move_dates(self, reservation_id: int) -> list[dt.date]:
        return list(self.db.scalars(select(Move.move_date).where(Move.reservation_id == reservation_id)))

    def occupants(self, reservation_id: int) -> dict[int, StayOccupancy]:
        rows = self.db.execute(select(Occupant.id, Occupant.date_from, Occupant.date_to, Occupant.role)
                               .where(Occupant.reservation_id == reservation_id))
        return {row_id: {"date_from": start, "date_to": end, "role": role} for row_id, start, end, role in rows}

    def apply(self, reservation_id: int, plan: ArrivalRoster) -> None:
        if plan.remove_ids:
            self.db.execute(delete(Occupant).where(
                Occupant.reservation_id == reservation_id, Occupant.id.in_(plan.remove_ids),
            ))
        if plan.move_ids:
            self.db.execute(update(Occupant).where(
                Occupant.reservation_id == reservation_id, Occupant.id.in_(plan.move_ids),
            ).values(date_from=plan.check_in))
