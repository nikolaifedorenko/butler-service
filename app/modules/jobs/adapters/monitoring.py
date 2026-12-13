"""Чтение состояния очереди из PostgreSQL для воркера и метрик."""

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.monitoring import ScheduleTiming
from .orm import FAILED, QUEUED, RUNNING, Job, Schedule


class SqlQueueMonitor:
    def __init__(self, db: Session) -> None:
        self.db = db

    def enabled_schedules(self) -> list[ScheduleTiming]:
        rows = self.db.execute(select(Schedule.name, Schedule.every_seconds, Schedule.next_run_at)
                          .where(Schedule.enabled.is_(True)))
        return [ScheduleTiming(name, every, next_run) for name, every, next_run in rows]

    def active_queue(self) -> tuple[int, int, dt.datetime | None]:
        queued, running, earliest_run_at = self.db.execute(
            select(func.count().filter(Job.status == QUEUED),
                   func.count().filter(Job.status == RUNNING),
                   func.min(Job.run_at).filter(Job.status == QUEUED))
            .where(Job.status.in_((QUEUED, RUNNING)))
        ).one()
        return queued, running, earliest_run_at

    def failed_since(self, since: dt.datetime) -> int:
        return self.db.scalar(select(func.count()).select_from(Job).where(Job.status == FAILED, Job.finished_at >= since)) or 0
