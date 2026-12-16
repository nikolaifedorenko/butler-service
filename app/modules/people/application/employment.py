"""Периоды работы сотрудника: приём → увольнение → повторный приём.

Дата увольнения считается ПОСЛЕДНИМ РАБОЧИМ ДНЁМ (включительно), дата повторного приёма —
ПЕРВЫМ рабочим днём. Между периодами сотрудник в графике неактивен (ячейки «—»),
но вся история (табель, отметки, документы) сохраняется.
"""
from __future__ import annotations

import datetime as dt

from app.core.time import now

from ..domain.employment import closing, employed_on, legacy_period, opening, ranges_from_periods
from ..ports.employment import EmploymentStore, Period, PeriodData, Worker

__all__ = [
    "close_period", "employed_on", "ensure_periods", "legacy_period", "open_period", "periods_of", "ranges_from_periods",
]


def ensure_periods(db: EmploymentStore, emp: Worker) -> list[Period]:
    """Если периодов ещё нет (старая база) — создать один по hired_at/dismissed_at."""
    recs = db.periods(emp.id)
    if recs:
        return recs
    period = db.add(legacy_period(emp), None, now())
    db.flush()
    return [period]


def periods_of(db: EmploymentStore, emp_id: int) -> list[Period]:
    return db.periods(emp_id)


def open_period(db: EmploymentStore, emp: Worker, since: dt.date, note: str = "",
                user_id: int | None = None) -> Period:
    """Новый период работы (приём или повторный приём после увольнения)."""
    cur = db.current(emp.id)
    if cur is not None:
        action = opening(cur.start_date, since)
        if action == "keep":
            return cur
        if action == "extend":
            cur.start_date = since          # период начался раньше — расширяем
            cur.note = note or cur.note
            db.flush()
            return cur
        cur.end_date = since - dt.timedelta(days=1)   # закрыли старый, открываем новый
        db.flush()
    period = db.add(PeriodData(emp.id, since, None, note), user_id, now())
    db.flush()
    return period


def close_period(db: EmploymentStore, emp: Worker, until: dt.date, note: str = "") -> None:
    """Увольнение: текущий период закрывается датой `until` (последний рабочий день включительно)."""
    cur = db.current(emp.id)
    if cur is None:
        return
    result = closing(cur.start_date, until, cur.note, note)
    if result is None:
        db.delete(cur)
    else:
        cur.end_date, cur.note = result
    db.flush()
