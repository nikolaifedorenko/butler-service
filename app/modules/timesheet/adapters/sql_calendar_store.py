"""Запросы в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.people.models import Employee

from ..ports import records
from ..ports.calendar_store import CalendarStore
from .orm import (
    DoublePayDay,
    VipDoublePay,
)


class SqlCalendarStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def employee(self, employee_id: int) -> records.Employee | None:
        return self.db.get(Employee, employee_id)

    def flush(self) -> None:
        self.db.flush()

    def days(self, year: int | None) -> list[records.DoublePayDay]:
        q = select(DoublePayDay).order_by(DoublePayDay.date)
        if year:
            q = q.where(DoublePayDay.date >= dt.date(year, 1, 1), DoublePayDay.date <= dt.date(year, 12, 31))
        return list(self.db.scalars(q))

    def vips(self, year: int | None) -> list[records.VipDoublePay]:
        vq = select(VipDoublePay).order_by(VipDoublePay.start_date.desc(), VipDoublePay.id.desc())
        if year:
            vq = vq.where(
                VipDoublePay.start_date <= dt.date(year, 12, 31), VipDoublePay.end_date >= dt.date(year, 1, 1)
            )
        return list(self.db.scalars(vq))

    def selected(self, dates: list[dt.date]) -> list[records.DoublePayDay]:
        return list(
            self.db.scalars(select(DoublePayDay).where(DoublePayDay.date.in_(dates)).order_by(DoublePayDay.date))
        )

    def add_day(self, date: dt.date, scope: str, note: str, author: int, at: dt.datetime) -> None:
        self.db.add(DoublePayDay(date=date, scope=scope, note=note, created_by=author, created_at=at))

    def add_vip(
        self, employee_id: int, start: dt.date, end: dt.date, note: str, author: int, name: str, at: dt.datetime
    ) -> records.VipDoublePay:
        vip = VipDoublePay(
            employee_id=employee_id,
            start_date=start,
            end_date=end,
            note=note,
            created_by=author,
            created_by_name=name,
            created_at=at,
        )
        self.db.add(vip)
        return vip

    def day(self, key: int) -> records.DoublePayDay | None:
        return self.db.get(DoublePayDay, key)

    def delete_day(self, item: records.DoublePayDay) -> None:
        self.db.delete(item)

    def vip(self, key: int) -> records.VipDoublePay | None:
        return self.db.get(VipDoublePay, key)

    def delete_vip(self, item: records.VipDoublePay) -> None:
        self.db.delete(item)


def calendar_store(db: Session) -> CalendarStore:
    return SqlCalendarStore(db)
