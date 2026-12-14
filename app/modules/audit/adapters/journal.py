"""Журнал аудита для списка и выгрузки."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Select, Text, cast, func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import AuditLog

from ..ports.journal import Entry, Filters


def _query(f: Filters) -> Select:
    stmt = select(AuditLog)
    if f.q:
        like = f"%{f.q}%"
        stmt = stmt.where(or_(AuditLog.target.ilike(like), cast(AuditLog.payload, Text).ilike(like),
                              AuditLog.actor_name.ilike(like), AuditLog.action.ilike(like)))
    if f.action:
        stmt = stmt.where(AuditLog.action == f.action)
    if f.actor:
        stmt = stmt.where(AuditLog.actor_name.ilike(f"%{f.actor}%"))
    if f.start:
        stmt = stmt.where(AuditLog.ts >= f.start)
    if f.stop:
        stmt = stmt.where(AuditLog.ts < f.stop)
    return stmt


class SqlJournalReader:
    def __init__(self, db: Session) -> None:
        self._db = db

    def count(self, filters: Filters) -> int:
        return self._db.execute(select(func.count()).select_from(_query(filters).subquery())).scalar_one()

    def entries(self, filters: Filters, limit: int, offset: int | None) -> Iterator[Entry]:
        stmt = _query(filters).order_by(AuditLog.ts.desc()).limit(limit)
        if offset is not None:
            stmt = stmt.order_by(AuditLog.id.desc()).offset(offset)
        for row in self._db.scalars(stmt):
            yield Entry(row.id, row.ts, row.actor_name, row.action, row.target, row.payload)

    def actions(self) -> list[str]:
        return list(self._db.scalars(select(AuditLog.action).distinct()))
