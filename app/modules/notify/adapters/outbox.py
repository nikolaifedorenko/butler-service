"""Журнал и атомарные операции над очередью уведомлений в сессии запроса."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.db import affected_rows
from app.core.media import Photo

from ..ports.outbox import QUEUED, SENDING, Delivery, Expired, NewDelivery, Outcome, Receipt
from .orm import NotifyDispatch

_GROUP_LOCK_NAMESPACE = 0x4E4F5449


class SqlOutbox:
    def __init__(self, db: Session) -> None:
        self.db = db

    def flush(self) -> None:
        self.db.flush()

    def photo(self, photo_id: int) -> Photo | None:
        return self.db.get(Photo, photo_id)

    def enqueue(self, snapshot: NewDelivery) -> NotifyDispatch:
        row = NotifyDispatch(**snapshot)
        self.db.add(row)
        return row

    def group_id(self, row_id: int) -> int | None:
        return self.db.scalar(select(NotifyDispatch.group_id).where(NotifyDispatch.id == row_id))

    def lock_group(self, group_id: int) -> None:
        # Конечные результаты группы читаются в том же порядке, в котором коммитятся.
        self.db.execute(select(func.pg_advisory_xact_lock(_GROUP_LOCK_NAMESPACE, group_id)))

    def take(self, row_id: int, from_status: str, at: dt.datetime) -> NotifyDispatch | None:
        stmt = (update(NotifyDispatch)
                .where(NotifyDispatch.id == row_id, NotifyDispatch.status == from_status)
                .values(status=SENDING, sending_at=at)
                .returning(NotifyDispatch))
        return self.db.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()

    def update_claim(self, row: Delivery, change: Receipt | Outcome) -> bool:
        updated = affected_rows(self.db.execute(
            update(NotifyDispatch)
            .where(NotifyDispatch.id == row.id, NotifyDispatch.status == SENDING,
                   NotifyDispatch.attempts == row.attempts, NotifyDispatch.sending_at == row.sending_at)
            .values(**change)
            .execution_options(synchronize_session=False)
        ))
        self.refresh(row)
        return updated == 1

    def refresh(self, row: Delivery) -> None:
        self.db.refresh(row)

    def group(self, group_id: int) -> Sequence[NotifyDispatch]:
        return self.db.scalars(select(NotifyDispatch).where(NotifyDispatch.group_id == group_id)
                               .execution_options(populate_existing=True)).all()

    def queued(self, ids: Sequence[int] | None) -> Sequence[NotifyDispatch]:
        query = select(NotifyDispatch).where(NotifyDispatch.status == QUEUED)
        if ids is not None:
            query = query.where(NotifyDispatch.id.in_(list(ids)))
        return self.db.scalars(query.order_by(NotifyDispatch.id)).all()

    def expire(self, before: dt.datetime, error: str) -> list[Expired]:
        stmt = (update(NotifyDispatch)
                .where(NotifyDispatch.status == SENDING, NotifyDispatch.sending_at < before)
                .values(status="failed", error=error, attempts=NotifyDispatch.attempts + 1)
                .returning(NotifyDispatch.id, NotifyDispatch.domain, NotifyDispatch.ref_id, NotifyDispatch.channel,
                           NotifyDispatch.attempts, NotifyDispatch.request_id)
                .execution_options(synchronize_session=False))
        return [Expired(*row) for row in self.db.execute(stmt)]

    def delivery(self, dispatch_id: int) -> NotifyDispatch | None:
        return self.db.get(NotifyDispatch, dispatch_id)

    def latest(self, limit: int) -> list[NotifyDispatch]:
        return list(self.db.scalars(select(NotifyDispatch)
                                    .order_by(NotifyDispatch.ts.desc(), NotifyDispatch.id.desc()).limit(limit)))

    def by_domain(self, domain: str, ref_id: int | None, limit: int) -> list[NotifyDispatch]:
        query = select(NotifyDispatch).where(NotifyDispatch.domain == domain)
        if ref_id is not None:
            query = query.where(NotifyDispatch.ref_id == ref_id)
        return list(self.db.scalars(query.order_by(NotifyDispatch.ts.desc(), NotifyDispatch.id.desc()).limit(limit)))
