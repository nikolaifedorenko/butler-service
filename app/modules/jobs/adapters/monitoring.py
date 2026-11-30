"""Чтение состояния очереди из PostgreSQL для воркера и метрик."""

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.monitoring import ScheduleTiming
from .orm import FAILED, QUEUED, RUNNING, Job, Schedule


def enabled_schedules(db: Session) -> list[ScheduleTiming]:
    rows = db.execute(select(Schedule.name, Schedule.every_seconds, Schedule.next_run_at)
                      .where(Schedule.enabled.is_(True)))
    return [ScheduleTiming(name, every, next_run) for name, every, next_run in rows]


def active_queue(db: Session) -> tuple[int, int, dt.datetime | None]:
    queued, running, earliest_run_at = db.execute(
        select(func.count().filter(Job.status == QUEUED),
               func.count().filter(Job.status == RUNNING),
               func.min(Job.run_at).filter(Job.status == QUEUED))
        .where(Job.status.in_((QUEUED, RUNNING)))
    ).one()
    return queued, running, earliest_run_at


def failed_since(db: Session, since: dt.datetime) -> int:
    return db.scalar(select(func.count()).select_from(Job).where(Job.status == FAILED, Job.finished_at >= since)) or 0
