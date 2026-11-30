"""Границы расчётных периодов и их порядок в календаре."""
from __future__ import annotations

import calendar
import datetime as dt

from ..domain.settings.types import GRANULARITY_HALF_MONTH, GRANULARITY_MONTH
from ..domain.types.entities import Employment, Period
from .errors import PeriodConfigurationMismatchError


def month_period(year: int, month: int) -> Period:
    last = calendar.monthrange(year, month)[1]
    return Period(dt.date(year, month, 1), dt.date(year, month, last))


def half_month_period(year: int, month: int, half: int) -> Period:
    last = calendar.monthrange(year, month)[1]
    if half == 1:
        return Period(dt.date(year, month, 1), dt.date(year, month, 15))
    return Period(dt.date(year, month, 16), dt.date(year, month, last))


def period_containing(day: dt.date, granularity: str, half: int | None = None) -> Period:
    if granularity != GRANULARITY_HALF_MONTH:
        return month_period(day.year, day.month)
    return half_month_period(day.year, day.month, 1 if day.day <= 15 else 2)


def period_granularity(period: Period) -> str | None:
    if period == period_containing(period.start, GRANULARITY_MONTH):
        return GRANULARITY_MONTH
    if period == period_containing(period.start, GRANULARITY_HALF_MONTH):
        return GRANULARITY_HALF_MONTH
    return None


def require_matching_granularity(period: Period, configured: str) -> None:
    saved = period_granularity(period)
    if saved is not None and saved != configured:
        raise PeriodConfigurationMismatchError


def next_period(period: Period, granularity: str) -> Period:
    if granularity != GRANULARITY_HALF_MONTH:
        nxt = period.end + dt.timedelta(days=1)
        return month_period(nxt.year, nxt.month)
    if period.start.day == 1:
        return half_month_period(period.start.year, period.start.month, 2)
    nxt = period.end + dt.timedelta(days=1)
    return half_month_period(nxt.year, nxt.month, 1)


def previous_period(period: Period, granularity: str) -> Period:
    if granularity != GRANULARITY_HALF_MONTH:
        prv = period.start - dt.timedelta(days=1)
        return month_period(prv.year, prv.month)
    if period.start.day == 1:
        prv = period.start - dt.timedelta(days=1)
        return half_month_period(prv.year, prv.month, 2)
    return half_month_period(period.start.year, period.start.month, 1)


def is_first_period(period: Period, employment: Employment, granularity: str) -> bool:
    """Первый период цепочки сотрудника — содержащий Employment.start (16.1 п.7, R35/R37)."""
    return previous_period(period, granularity).end < employment.start
