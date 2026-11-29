"""Оценка просрочки задач на одном снимке расписаний."""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class ScheduleTiming:
    name: str
    every_seconds: int
    next_run_at: dt.datetime


@dataclass(frozen=True)
class ScheduleHealth:
    lags: dict[str, float]
    overdue: list[str]


def evaluate_schedules(schedules: Iterable[ScheduleTiming], moment: dt.datetime) -> ScheduleHealth:
    """Просрочка в секундах и имена расписаний сверх трёх периодов, минимум двух минут."""
    lags: dict[str, float] = {}
    overdue: list[str] = []
    for schedule in schedules:
        lag = max(0.0, (moment - schedule.next_run_at).total_seconds())
        lags[schedule.name] = lag
        if lag > max(120, 3 * schedule.every_seconds):
            overdue.append(schedule.name)
    return ScheduleHealth(lags, sorted(overdue))
