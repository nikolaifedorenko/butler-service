"""Запросы блоков и интервалов OOO. Транзакцией и блокировкой управляет предпросмотр."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.identity import User
from app.modules.people.application.catalog import Employee

from ..ports import availability as records
from .orm import Block, BlockNight, Ooo


class SqlAvailabilityStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def block(self, bid: int, *, refresh: bool = False) -> Block | None:
        return self.db.get(Block, bid, populate_existing=refresh)

    def blocks(self, first: dt.date | None, last: dt.date | None) -> Iterable[Block]:
        stmt = select(Block)
        if first is not None:
            assert last is not None
            stmt = stmt.where(Block.start <= last, Block.end > first)
        return self.db.scalars(stmt)

    def new_block(self, title: str, start: dt.date, end: dt.date, author_id: int | None) -> Block:
        block = Block(title=title, start=start, end=end, author_id=author_id)
        self.db.add(block)
        return block

    def delete_block(self, row: records.Block) -> None:
        self.db.execute(delete(BlockNight).where(BlockNight.block_id == row.id))
        self.db.delete(row)

    def nights(self, bid: int) -> Iterable[BlockNight]:
        return self.db.scalars(select(BlockNight).where(BlockNight.block_id == bid).order_by(BlockNight.night))

    def nights_of(self, ids: list[int]) -> Iterable[BlockNight]:
        return self.db.scalars(select(BlockNight).where(BlockNight.block_id.in_(ids)))

    def replace_nights(self, bid: int, nights: Iterable[tuple[int, dt.date, int]]) -> None:
        self.db.execute(delete(BlockNight).where(BlockNight.block_id == bid))
        self.db.add_all(BlockNight(block_id=bid, category_id=c, night=n, quantity=q) for c, n, q in nights)

    def hold(self, oid: int, *, refresh: bool = False) -> Ooo | None:
        return self.db.get(Ooo, oid, populate_existing=refresh)

    def holds(self, first: dt.date | None, last: dt.date | None) -> Iterable[Ooo]:
        stmt = select(Ooo)
        if first is not None:
            assert last is not None
            stmt = stmt.where(Ooo.start <= last, Ooo.end >= first)
        return self.db.scalars(stmt)

    def holds_for_unit(self, uid: int, start: dt.date, end: dt.date) -> Iterable[Ooo]:
        return self.db.scalars(select(Ooo).where(Ooo.unit_id == uid, Ooo.start <= end, Ooo.end >= start))

    def new_hold(self, author_id: int | None) -> Ooo:
        row = Ooo(author_id=author_id)
        self.db.add(row)
        return row

    def delete_hold(self, row: records.Ooo) -> None:
        self.db.delete(row)

    def authors(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        return {uid: short or full or name for uid, name, short, full in self.db.execute(
            select(User.id, User.username, Employee.short_name, Employee.full_name)
            .outerjoin(Employee, Employee.id == User.employee_id).where(User.id.in_(ids)))}

    def flush(self) -> None:
        self.db.flush()

    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None:
        audit(self.db, principal, action, target, payload)
