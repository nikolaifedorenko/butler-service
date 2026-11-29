"""Чтение состояния очереди из PostgreSQL для воркера и метрик."""

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.monitoring import ScheduleTiming
from .orm import DONE, FAILED, QUEUED, RUNNING, Job, Schedule


def enabled_schedules(db: Session) -> list[ScheduleTiming]:
    rows = db.execute(select(Schedule.name, Schedule.every_seconds, Schedule.next_run_at)
                      .where(Schedule.enabled.is_(True)))
    return [ScheduleTiming(name, every, next_run) for name, every, next_run in rows]


def queue_counts(db: Session) -> dict[str, int]:
    counts = dict.fromkeys((QUEUED, RUNNING, DONE, FAILED), 0)
    counts.update(dict(db.execute(select(Job.status, func.count()).group_by(Job.status)).all()))
    return counts


def failed_since(db: Session, since: dt.datetime) -> int:
    return db.scalar(select(func.count()).select_from(Job).where(Job.status == FAILED, Job.finished_at >= since)) or 0
