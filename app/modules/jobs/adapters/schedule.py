"""Чтение и изменение расписания в транзакции воркера."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.db import affected_rows, transaction

from ..domain.monitoring import ScheduleTiming
from ..domain.status import QUEUED, RUNNING
from .orm import Job, Schedule


class SqlScheduleStore:
    def __init__(self, db: Session) -> None:
        self.db = db
        self._rows: dict[str, Schedule] = {}

    def load_names(self) -> tuple[str, ...]:
        self._rows = {row.name: row for row in self.db.scalars(select(Schedule))}
        return tuple(self._rows)

    def create(self, name: str, every: int, moment: dt.datetime) -> None:
        self.db.add(Schedule(name=name, every_seconds=every, next_run_at=moment, enabled=True))

    def enable(self, name: str, every: int) -> None:
        row = self._rows[name]
        row.every_seconds = every
        row.enabled = True

    def disable(self, name: str) -> None:
        self._rows[name].enabled = False

    def lock_due(self, moment: dt.datetime) -> list[ScheduleTiming]:
        rows = self.db.scalars(select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_run_at <= moment)
                               .order_by(Schedule.next_run_at).with_for_update(skip_locked=True))
        self._rows = {row.name: row for row in rows}
        return [ScheduleTiming(row.name, row.every_seconds, row.next_run_at) for row in self._rows.values()]

    def enqueue_once(self, name: str, moment: dt.datetime, max_attempts: int) -> int:
        added = self.db.execute(pg_insert(Job).values(
            name=name, payload={}, status=QUEUED, run_at=moment, attempts=0,
            max_attempts=max_attempts, schedule_name=name, last_error="", created_at=moment,
        ).on_conflict_do_nothing(index_elements=["schedule_name"],
                                 index_where=(Job.schedule_name.is_not(None)) & Job.status.in_((QUEUED, RUNNING))))
        return affected_rows(added)

    def advance(self, name: str, moment: dt.datetime, next_run: dt.datetime) -> None:
        row = self._rows[name]
        row.last_run_at = moment
        row.next_run_at = next_run

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)
