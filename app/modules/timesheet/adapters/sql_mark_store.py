"""Запросы в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt
from typing import cast

from sqlalchemy import String, select
from sqlalchemy.orm import Session

from app.core.db import lock_employee
from app.modules.people.models import Employee

from ..ports import records
from ..ports.mark_store import MarkStore
from .orm import (
    Punch,
    ScheduleAbsence,
    TabelDay,
)


class SqlMarkStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def employee(self, employee_id: int) -> records.Employee | None:
        return self.db.get(Employee, employee_id)

    def day(self, employee_id: int, date: dt.date) -> records.TabelDay | None:
        return self.db.scalar(select(TabelDay).where(TabelDay.employee_id == employee_id, TabelDay.date == date))

    def flush(self) -> None:
        self.db.flush()

    def latest(self, emp_id: int) -> records.Punch | None:
        return self.db.scalar(
            select(Punch).where(Punch.employee_id == emp_id).order_by(Punch.ts.desc(), Punch.id.desc()).limit(1)
        )

    def recent(self, emp_id: int) -> records.Punch | None:
        return self.db.scalar(select(Punch).where(Punch.employee_id == emp_id).order_by(Punch.ts.desc()).limit(1))

    def following(self, emp_id: int, ts: dt.datetime) -> records.Punch | None:
        marks = select(Punch).where(Punch.employee_id == emp_id)
        return self.db.scalar(marks.where(Punch.ts >= ts).order_by(Punch.ts, Punch.id).limit(1))

    def previous(self, emp_id: int, ts: dt.datetime) -> records.Punch | None:
        marks = select(Punch).where(Punch.employee_id == emp_id)
        return self.db.scalar(marks.where(Punch.ts < ts).order_by(Punch.ts.desc(), Punch.id.desc()).limit(1))

    def absence(self, emp_id: int, now: dt.datetime) -> records.ScheduleAbsence | None:
        return self.db.scalar(
            select(ScheduleAbsence)
            .where(
                ScheduleAbsence.employee_id == emp_id,
                ScheduleAbsence.start_utc <= now,
                ScheduleAbsence.end_utc > now,
                ScheduleAbsence.kind_id.is_not(None),
            )
            .limit(1)
        )

    def marks(self, emp_id: int, lo: dt.datetime, hi: dt.datetime) -> list[records.Punch]:
        return list(
            self.db.scalars(
                select(Punch)
                .where(Punch.employee_id == emp_id, Punch.ts >= lo, Punch.ts < hi)
                .order_by(Punch.ts, Punch.id)
            ).all()
        )

    def add(self, employee_id: int, ts: dt.datetime, kind: str, source: str, author: int, note: str) -> records.Punch:
        p = Punch(employee_id=employee_id, ts=ts, kind=kind, source=source, created_by=author, note=note)
        self.db.add(p)
        return p

    def journal(
        self, employee_id: int | None, window: tuple[dt.datetime, dt.datetime] | None, limit: int | None
    ) -> list[records.Punch]:
        stmt = select(Punch).order_by(Punch.ts.desc())
        if employee_id is not None:
            stmt = stmt.where(Punch.employee_id == employee_id)
        if window is not None:
            stmt = stmt.where(Punch.ts >= window[0], Punch.ts < window[1])
        return list(self.db.scalars(stmt.limit(limit)))

    def employees(self, ids: set[int]) -> list[records.Employee]:
        return list(self.db.scalars(select(Employee).where(Employee.id.in_(ids))))

    def punch(self, key: int) -> records.Punch | None:
        return self.db.get(Punch, key)

    def delete(self, row: records.Punch) -> None:
        self.db.delete(row)

    def note_limit(self) -> int | None:
        return cast(String, Punch.__table__.c.note.type).length

    def lock_employee(self, employee_id: int) -> None:
        lock_employee(self.db, employee_id)


def mark_store(db: Session) -> MarkStore:
    return SqlMarkStore(db)
