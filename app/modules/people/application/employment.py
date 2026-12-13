"""Периоды работы сотрудника: приём → увольнение → повторный приём.

Дата увольнения считается ПОСЛЕДНИМ РАБОЧИМ ДНЁМ (включительно), дата повторного приёма —
ПЕРВЫМ рабочим днём. Между периодами сотрудник в графике неактивен (ячейки «—»),
но вся история (табель, отметки, документы) сохраняется.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from app.core.time import now

from ..ports.employment import EmploymentStore, Period, PeriodData, Worker


def legacy_period(emp: Worker) -> PeriodData:
    """Исторический интервал по датам карточки. Возвращает незаписанную строку."""
    return PeriodData(employee_id=emp.id, start_date=emp.hired_at or dt.date(2020, 1, 1),
                      end_date=emp.dismissed_at if not emp.active else None,
                      note="восстановлено по дате приёма/увольнения")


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


def employed_on(periods: Iterable[Period], date: dt.date) -> bool:
    return any(p.start_date <= date and (p.end_date is None or p.end_date >= date) for p in periods)


def ranges_from_periods(periods: Iterable[Period], first: dt.date,
                        last: dt.date) -> list[dict]:
    """То же, что employed_ranges, но по уже загруженным периодам (без запроса).

    Нужен в сборке сетки месяца: периоды всех сотрудников выбираются одним запросом,
    поэтому запрашивать их заново для каждой строки не нужно.
    """
    out = []
    for p in periods:
        s = max(p.start_date, first)
        e = min(p.end_date, last) if p.end_date else last
        if s <= e:
            out.append({"start": s.isoformat(), "end": e.isoformat(),
                        "open": p.end_date is None, "note": p.note or ""})
    return out


def open_period(db: EmploymentStore, emp: Worker, since: dt.date, note: str = "",
                user_id: int | None = None) -> Period:
    """Новый период работы (приём или повторный приём после увольнения)."""
    cur = db.current(emp.id)
    if cur is not None:
        if cur.start_date == since:
            return cur
        if cur.start_date > since:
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
    if until < cur.start_date:
        db.delete(cur)
    else:
        cur.end_date = until
        if note:
            cur.note = note
    db.flush()
