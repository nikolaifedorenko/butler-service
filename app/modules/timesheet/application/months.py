"""Загрузка настроек и команды расчётного месяца."""
from __future__ import annotations

import datetime as dt

from .calendar_periods import (
    half_month_period as half_month_period,
)
from .calendar_periods import (
    is_first_period as is_first_period,
)
from .calendar_periods import (
    month_period as month_period,
)
from .calendar_periods import (
    next_period as next_period,
)
from .calendar_periods import (
    period_containing as period_containing,
)
from .calendar_periods import (
    previous_period as previous_period,
)


def settings_for_now(now: dt.datetime, ports):
    """Settings месяца, содержащего ЛОКАЛЬНОЕ «сегодня», и это «сегодня» (16.2,
    16.1 п.7).

    «Сегодня» — по tz объекта (§4.4), а tz сам живёт в Settings: двухшаговое
    уточнение — месяц по UTC-дню даёт tz, по нему считается локальный день,
    итоговая версия справочников грузится для месяца локального дня. В обычном
    случае (месяцы совпали) второго load нет вовсе; на границе месяцев
    доска/вкладка берёт версию нового месяца, а не прошлого. Уточнение однократное
    (без цикла до неподвижной точки): смена tz между версиями на самой границе —
    крайний случай, достаточный по прецеденту /periods. Возврат: (settings, today).
    """
    from ..domain.time.today_of import today_of

    utc_day = now.astimezone(dt.UTC).date()
    utc_period = month_period(utc_day.year, utc_day.month)
    st = ports.settings.load(utc_period)
    today = today_of(now, st)
    local_period = month_period(today.year, today.month)
    if local_period != utc_period:
        # обычный случай — тот же месяц: второй load не выполняем вовсе (бюджет
        # «≤ 5 батч-запросов», 16.1 п.5, не растёт даже у порта без кэша)
        st = ports.settings.load(local_period)
    return st, today


def close_month(employee_id: str, year: int, month: int, now, ports):
    """Обёртка «Закрыть месяц» (16.6): пробрасывает now (v7/R10)."""
    from .close_period import close_period
    return close_period(employee_id, month_period(year, month), now, ports)


def recalculate_month(employee_id: str, year: int, month: int, now, ports):
    """Обёртка «Пересчитать» (16.6): пробрасывает now."""
    from .recalculate import recalculate
    return recalculate(employee_id, month_period(year, month), now, ports)
