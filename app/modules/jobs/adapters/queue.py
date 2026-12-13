"""Блокировки очереди и условное завершение действующей попытки в PostgreSQL."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy import Update, select, update
from sqlalchemy.orm import Session

from app.core.db import transaction

from ..domain.status import DONE, FAILED, QUEUED, RUNNING
from ..ports.queue import Claimed, Expired, NewJob
from .orm import Job


def _update_active_attempt(job: Claimed, moment: dt.datetime) -> Update:
    return update(Job).where(Job.id == job.id, Job.status == RUNNING,
                             Job.attempts == job.attempts, Job.locked_until >= moment)


class SqlQueueStore:
    def __init__(self, db: Session) -> None:
        self.db = db
        self._locked: Job
        self._expired: dict[int, Job] = {}

    def commit(self) -> None:
        self.db.commit()

    def flush(self) -> None:
        self.db.flush()

    def rollback(self) -> None:
        self.db.rollback()

    def add(self, job: NewJob, *, commit: bool) -> int:
        row = Job(name=job.name, payload=job.payload, run_at=job.run_at, max_attempts=job.max_attempts,
                  schedule_name=job.schedule_name, request_id=job.request_id, subject_id=job.subject_id)
        self.db.add(row)
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return row.id

    def lock_next(self, moment: dt.datetime) -> bool:
        row = self.db.scalars(select(Job).where(Job.status == QUEUED, Job.run_at <= moment)
                              .order_by(Job.run_at, Job.id).limit(1).with_for_update(skip_locked=True)).first()
        if row is None:
            return False
        self._locked = row
        return True

    def start_locked(self, moment: dt.datetime, until: dt.datetime) -> Claimed:
        job = self._locked
        job.status = RUNNING
        job.attempts += 1
        job.started_at = moment
        job.locked_until = until
        return Claimed(job.id, job.name, dict(job.payload or {}), job.attempts, job.max_attempts,
                       job.request_id, job.subject_id)

    def finish_active(self, job: Claimed, moment: dt.datetime) -> bool:
        return self.db.scalar(_update_active_attempt(job, moment).values(
            status=DONE, finished_at=moment, locked_until=None).returning(Job.id)) is not None

    def fail_active(self, job: Claimed, moment: dt.datetime, error: str, retry_at: dt.datetime | None) -> str | None:
        change = _update_active_attempt(job, moment).values(last_error=error, locked_until=None)
        if retry_at is not None:
            change = change.values(status=QUEUED, run_at=retry_at)
        else:
            change = change.values(status=FAILED, finished_at=moment)
        return self.db.scalar(change.returning(Job.status))

    def lock_expired(self, moment: dt.datetime) -> list[Expired]:
        rows = self.db.scalars(select(Job).where(Job.status == RUNNING, Job.locked_until < moment)
                               .with_for_update(skip_locked=True))
        self._expired = {row.id: row for row in rows}
        return [Expired(row.id, row.name, row.attempts, row.max_attempts, row.request_id, row.subject_id)
                for row in self._expired.values()]

    def recover(self, job_id: int, status: str, moment: dt.datetime, reason: str) -> None:
        job = self._expired[job_id]
        job.last_error = reason
        job.locked_until = None
        job.status = status
        if status == QUEUED:
            job.run_at = moment
        else:
            job.finished_at = moment


class SqlWorkerSessions:
    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory

    @contextmanager
    def control(self) -> Iterator[SqlQueueStore]:
        with self.factory() as db:
            yield SqlQueueStore(db)

    @contextmanager
    def attempt(self) -> Iterator[tuple[SqlQueueStore, Session]]:
        with self.factory() as db, transaction(db):
            yield SqlQueueStore(db), db
