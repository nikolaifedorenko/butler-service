"""Запросы в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.people.models import Employee

from ..ports import records
from ..ports.absence_records import AbsenceRecords
from .orm import (
    ScheduleAbsence,
    ShiftType,
    TabelDay,
)


class SqlAbsenceRecords:
    def __init__(self, db: Session) -> None:
        self.db = db

    def employee(self, employee_id: int) -> records.Employee | None:
        return self.db.get(Employee, employee_id)

    def day(self, employee_id: int, date: dt.date) -> records.TabelDay | None:
        return self.db.scalar(select(TabelDay).where(TabelDay.employee_id == employee_id, TabelDay.date == date))

    def days(self, employee_id: int, since: dt.date, day: dt.date) -> list[records.TabelDay]:
        return list(
            self.db.scalars(
                select(TabelDay).where(
                    TabelDay.employee_id == employee_id, TabelDay.date >= since, TabelDay.date <= day
                )
            )
        )

    def all_days(self, employee_id: int) -> list[records.TabelDay]:
        return list(
            self.db.scalars(select(TabelDay).where(TabelDay.employee_id == employee_id).order_by(TabelDay.date))
        )

    def shift(self, kind_id: int) -> records.ShiftType | None:
        return self.db.get(ShiftType, kind_id)

    def absences(self, employee_id: int, day_lo: dt.datetime, day_hi: dt.datetime) -> list[records.ScheduleAbsence]:
        return list(
            self.db.scalars(
                select(ScheduleAbsence)
                .where(
                    ScheduleAbsence.employee_id == employee_id,
                    ScheduleAbsence.start_utc < day_hi,
                    ScheduleAbsence.end_utc > day_lo,
                )
                .order_by(ScheduleAbsence.start_utc)
            )
        )


def absence_records(db: Session) -> AbsenceRecords:
    return SqlAbsenceRecords(db)
