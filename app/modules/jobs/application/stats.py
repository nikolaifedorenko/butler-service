"""Состояние очереди для наблюдения: насколько опаздывают расписания, сколько активных задач,
сколько провалилось. По запаздыванию расписания видно, что воркер не работает: пока он жив, срок
следующего запуска каждой периодической задачи лежит в будущем."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.time import now as _now

from ..adapters import monitoring
from ..domain.monitoring import ScheduleHealth, evaluate_schedules


def schedule_health(db: Session, *, now: dt.datetime | None = None) -> ScheduleHealth:
    """Просрочка и превышение предела из одного снимка включённых расписаний."""
    moment = now or _now()
    return evaluate_schedules(monitoring.enabled_schedules(db), moment)


def schedule_lags(db: Session, *, now: dt.datetime | None = None) -> dict[str, float]:
    """Секунды просрочки каждого включённого расписания (0 — срок ещё не наступил)."""
    return schedule_health(db, now=now).lags


def overdue(db: Session, *, now: dt.datetime | None = None) -> list[str]:
    """Имена расписаний, просроченных настолько, что воркер, вероятно, не работает."""
    return schedule_health(db, now=now).overdue


@dataclass(frozen=True)
class ActiveQueue:
    queued: int
    running: int
    oldest_ready_wait_seconds: float


def active_queue(db: Session, *, now: dt.datetime | None = None) -> ActiveQueue:
    """Размер очереди и время ожидания с момента готовности к запуску."""
    moment = now or _now()
    queued, running, earliest_run_at = monitoring.active_queue(db)
    wait = 0.0 if earliest_run_at is None else max(0.0, (moment - earliest_run_at).total_seconds())
    return ActiveQueue(queued, running, wait)


def failed_since(db: Session, hours: int = 24, *, now: dt.datetime | None = None) -> int:
    """Сколько задач окончательно провалилось за последние hours часов."""
    since = (now or _now()) - dt.timedelta(hours=hours)
    return monitoring.failed_since(db, since)
