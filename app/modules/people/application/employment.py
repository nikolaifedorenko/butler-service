"""Периоды работы сотрудника: приём → увольнение → повторный приём.

Дата увольнения считается ПОСЛЕДНИМ РАБОЧИМ ДНЁМ (включительно), дата повторного приёма —
ПЕРВЫМ рабочим днём. Между периодами сотрудник в графике неактивен (ячейки «—»),
но вся история (табель, отметки, документы) сохраняется.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import now

from ..adapters.orm import Employee, EmploymentPeriod


def legacy_period(emp: Employee) -> EmploymentPeriod:
    """Исторический интервал по датам карточки. Возвращает незаписанную строку."""
    return EmploymentPeriod(employee_id=emp.id, start_date=emp.hired_at or dt.date(2020, 1, 1),
                            end_date=emp.dismissed_at if not emp.active else None,
                            note="восстановлено по дате приёма/увольнения")


def ensure_periods(db: Session, emp: Employee) -> list[EmploymentPeriod]:
    """Если периодов ещё нет (старая база) — создать один по hired_at/dismissed_at."""
    recs = list(db.scalars(select(EmploymentPeriod).where(
        EmploymentPeriod.employee_id == emp.id).order_by(EmploymentPeriod.start_date)))
    if recs:
        return recs
    period = legacy_period(emp)
    db.add(period)
    db.flush()
    return [period]


def periods_of(db: Session, emp_id: int) -> list[EmploymentPeriod]:
    return list(db.scalars(select(EmploymentPeriod).where(
        EmploymentPeriod.employee_id == emp_id).order_by(EmploymentPeriod.start_date)))


def employed_on(periods: Iterable[EmploymentPeriod], date: dt.date) -> bool:
    return any(p.start_date <= date and (p.end_date is None or p.end_date >= date) for p in periods)


def ranges_from_periods(periods: Iterable[EmploymentPeriod], first: dt.date,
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


def open_period(db: Session, emp: Employee, since: dt.date, note: str = "",
                user_id: int | None = None) -> EmploymentPeriod:
    """Новый период работы (приём или повторный приём после увольнения)."""
    cur = db.scalar(select(EmploymentPeriod).where(
        EmploymentPeriod.employee_id == emp.id,
        EmploymentPeriod.end_date.is_(None)).order_by(EmploymentPeriod.start_date.desc()))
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
    period = EmploymentPeriod(employee_id=emp.id, start_date=since, end_date=None,
                              note=note, created_by=user_id, created_at=now())
    db.add(period)
    db.flush()
    return period


def close_period(db: Session, emp: Employee, until: dt.date, note: str = "") -> None:
    """Увольнение: текущий период закрывается датой `until` (последний рабочий день включительно)."""
    cur = db.scalar(select(EmploymentPeriod).where(
        EmploymentPeriod.employee_id == emp.id,
        EmploymentPeriod.end_date.is_(None)).order_by(EmploymentPeriod.start_date.desc()))
    if cur is None:
        return
    if until < cur.start_date:
        db.delete(cur)
    else:
        cur.end_date = until
        if note:
            cur.note = note
    db.flush()
