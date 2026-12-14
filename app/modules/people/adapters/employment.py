"""Хранение периодов работы в сессии кадрового сценария или табеля."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ports.employment import Period, PeriodData
from .orm import EmploymentPeriod


class SqlEmploymentStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def periods(self, employee_id: int) -> list[Period]:
        return list(self.db.scalars(select(EmploymentPeriod).where(
            EmploymentPeriod.employee_id == employee_id).order_by(EmploymentPeriod.start_date)))

    def current(self, employee_id: int) -> EmploymentPeriod | None:
        return self.db.scalar(select(EmploymentPeriod).where(
            EmploymentPeriod.employee_id == employee_id,
            EmploymentPeriod.end_date.is_(None)).order_by(EmploymentPeriod.start_date.desc()))

    def add(self, data: PeriodData, user_id: int | None, created_at: dt.datetime) -> EmploymentPeriod:
        period = EmploymentPeriod(employee_id=data.employee_id, start_date=data.start_date, end_date=data.end_date,
                                  note=data.note, created_by=user_id, created_at=created_at)
        self.db.add(period)
        return period

    def delete(self, period: Period) -> None:
        self.db.delete(period)

    def flush(self) -> None:
        self.db.flush()
