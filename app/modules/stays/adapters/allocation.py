"""Данные распределения в общей сессии бронирования, без фиксации транзакции."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, SessionTransaction

from app.modules.fund.application.catalog import UnitLineage
from app.modules.fund.application.fund_versions import FundTimeline, fund_for
from app.modules.guests.application.catalog import GuestPref

from ..domain.prefs import Pref
from ..ports.allocation import BlockDemand
from ..ports.reservations import Assignment as AssignmentRecord
from .orm import Assignment, Block, BlockNight, Move, Occupant, Ooo, Reservation

_CACHE_KEY = "stays_allocation"


@event.listens_for(Session, "after_soft_rollback")
def _discard_allocation(db: Session, _previous: SessionTransaction) -> None:
    """Откат транзакции или точки сохранения не очищает словарь сессии."""
    db.info.pop(_CACHE_KEY, None)


class SqlAllocationStore[State]:
    def __init__(self, db: Session) -> None:
        self.db = db

    def reservations(self, statuses: Sequence[str], today: dt.date) -> Iterable[Reservation]:
        return self.db.scalars(select(Reservation).where(Reservation.status.in_(statuses),
                                                         Reservation.check_out >= today)
                               .order_by(Reservation.id))

    def holds(self, first: dt.date) -> Sequence[Ooo]:
        return self.db.scalars(select(Ooo).where(Ooo.end >= first)).all()

    def demand(self, today: dt.date) -> Sequence[BlockDemand]:
        rows = self.db.execute(select(BlockNight.block_id, BlockNight.category_id, BlockNight.night,
                                      BlockNight.quantity, Block.title)
                               .join(Block, Block.id == BlockNight.block_id).where(BlockNight.night >= today))
        return [BlockDemand(*row) for row in rows]

    def fund(self, first: dt.date, last: dt.date) -> FundTimeline:
        return fund_for(self.db, first, last)

    def moves(self, ids: list[int]) -> Iterable[tuple[int, dt.date, int]]:
        for row in self.db.scalars(select(Move).where(Move.reservation_id.in_(ids))):
            yield row.reservation_id, row.move_date, row.category_id

    def main_preferences(self, ids: list[int]) -> Iterable[tuple[int, Pref]]:
        main = select(
            Occupant.reservation_id,
            Occupant.guest_id,
            func.row_number().over(
                partition_by=Occupant.reservation_id,
                order_by=(Occupant.date_from, Occupant.id),
            ).label("rank"),
        ).where(Occupant.reservation_id.in_(ids), Occupant.role == "main").subquery()
        rows = self.db.execute(select(main.c.reservation_id, GuestPref)
                               .join(GuestPref, GuestPref.guest_id == main.c.guest_id).where(main.c.rank == 1))
        for rid, pref in rows:
            yield rid, Pref(pref.kind, pref.ref_id, pref.priority)

    def lineage(self) -> list[tuple[int, int]]:
        return [(p, u) for p, u in self.db.execute(select(UnitLineage.predecessor_id, UnitLineage.unit_id))]

    def assignments(self, ids: list[int]) -> Iterable[Assignment]:
        return self.db.scalars(select(Assignment).where(Assignment.reservation_id.in_(ids)))

    def window_assignments(self, today: dt.date) -> Iterable[Assignment]:
        in_window = select(Reservation.id).where(Reservation.check_out >= today)
        return self.db.scalars(select(Assignment).where(Assignment.reservation_id.in_(in_window)))

    def delete(self, row: AssignmentRecord) -> None:
        self.db.delete(row)

    def add(self, rid: int, index: int) -> Assignment:
        row = Assignment(reservation_id=rid, seg_index=index)
        self.db.add(row)
        return row

    def flush(self) -> None:
        self.db.flush()

    def remember(self, state: State) -> None:
        self.db.info[_CACHE_KEY] = state

    def cached(self) -> State | None:
        return self.db.info.get(_CACHE_KEY)

    def invalidate(self) -> None:
        self.db.info.pop(_CACHE_KEY, None)
