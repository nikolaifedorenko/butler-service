"""Запросы в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.audit import AuditLog
from app.modules.people.models import Employee

from ..ports import records
from ..ports.engine_records import EngineRecords
from .orm import (
    DayModifier,
    DeferredCarry,
    DoublePayDay,
    EngineSettingsVersion,
    PeriodClosing,
    TabelDay,
    VipDoublePay,
)


class SqlEngineRecords:
    def __init__(self, db: Session) -> None:
        self.db = db

    def employee(self, employee_id: int) -> records.Employee | None:
        return self.db.get(Employee, employee_id)

    def day(self, employee_id: int, date: dt.date) -> records.TabelDay | None:
        return self.db.scalar(select(TabelDay).where(TabelDay.employee_id == employee_id, TabelDay.date == date))

    def flush(self) -> None:
        self.db.flush()

    def version(self, key: int) -> records.EngineSettingsVersion | None:
        return self.db.get(EngineSettingsVersion, key)

    def versions(self) -> list[records.EngineSettingsVersion]:
        return list(
            self.db.scalars(
                select(EngineSettingsVersion)
                .order_by(EngineSettingsVersion.valid_from.desc(), EngineSettingsVersion.id.desc())
                .limit(50)
            )
        )

    def latest(self) -> int | None:
        return self.db.scalar(select(func.max(EngineSettingsVersion.id)))

    def last_closed(self) -> dt.date | None:
        return self.db.scalar(select(func.max(PeriodClosing.period_start)))

    def closed(self, start: dt.date) -> list[tuple[int, dt.date]]:
        rows = self.db.execute(
            select(PeriodClosing.employee_id, PeriodClosing.period_end).where(PeriodClosing.period_start == start)
        ).all()
        return [(employee_id, end) for employee_id, end in rows]

    def later(self, start: dt.date) -> int | None:
        return self.db.scalar(select(PeriodClosing.id).where(PeriodClosing.period_start > start).limit(1))

    def publish(self, start: dt.date, payload: dict, note: str, author: str) -> records.EngineSettingsVersion:
        v = EngineSettingsVersion(valid_from=start, payload=payload, note=note, created_by_name=author)
        self.db.add(v)
        return v

    def lock(self, latest: int) -> None:
        self.db.execute(text("UPDATE engine_settings_versions SET id = id WHERE id = :id"), {"id": latest})

    def used_codes(self, removed: set[str]) -> list[str]:
        return sorted(set(self.db.scalars(select(TabelDay.code).where(TabelDay.code.in_(removed)).distinct())))

    def tariffs(self, start: dt.date, weights: list[str]) -> list[str]:
        closed = select(PeriodClosing.id).where(
            PeriodClosing.employee_id == DeferredCarry.employee_id,
            PeriodClosing.period_start == DeferredCarry.period_start,
        )
        return sorted(
            set(
                self.db.scalars(
                    select(DeferredCarry.tariff)
                    .where(
                        DeferredCarry.period_start >= start, DeferredCarry.tariff.not_in(weights), ~closed.exists()
                    )
                    .distinct()
                )
            )
        )

    def modifiers(self, first: dt.date, last: dt.date) -> list[records.DayModifier]:
        return list(
            self.db.scalars(
                select(DayModifier)
                .where(
                    ((DayModifier.date >= first) & (DayModifier.date <= last)) | (DayModifier.period_start == first)
                )
                .order_by(DayModifier.date, DayModifier.id)
            )
        )

    def matching(self, name: str, employee_id: int | None, group: str) -> list[records.DayModifier]:
        q = select(DayModifier).where(
            DayModifier.name == name, DayModifier.employee_id == employee_id, DayModifier.group == (group or "")
        )
        return list(self.db.scalars(q))

    def boundary(self, valid_from: dt.date) -> dt.date | None:
        return self.db.scalar(
            select(func.min(EngineSettingsVersion.valid_from)).where(EngineSettingsVersion.valid_from > valid_from)
        )

    def add(self, values: dict) -> records.DayModifier:
        m = DayModifier(**values)
        self.db.add(m)
        return m

    def modifier(self, key: int) -> records.DayModifier | None:
        return self.db.get(DayModifier, key)

    def delete(self, item: records.DayModifier) -> None:
        self.db.delete(item)

    def employees(self) -> list[records.Employee]:
        return list(self.db.scalars(select(Employee).where(Employee.deleted_at.is_(None))))

    def upcoming(self, day: dt.date) -> list[records.EngineSettingsVersion]:
        return list(
            self.db.scalars(
                select(EngineSettingsVersion)
                .where(EngineSettingsVersion.valid_from > day)
                .order_by(EngineSettingsVersion.valid_from)
                .limit(10)
            )
        )

    def pending(self, day: dt.date) -> list[records.DayModifier]:
        return list(
            self.db.scalars(
                select(DayModifier)
                .where(or_(DayModifier.date > day, DayModifier.period_start > day))
                .order_by(DayModifier.date, DayModifier.id)
                .limit(15)
            )
        )

    def employee_names(self, employee_ids: set[int]) -> dict[int, str]:
        return {
            employee_id: name
            for employee_id, name in self.db.execute(
                select(Employee.id, Employee.full_name).where(Employee.id.in_(employee_ids))
            )
        }

    def events(self, actions: tuple[str, ...], since: dt.datetime) -> Sequence[AuditLog]:
        return list(
            self.db.scalars(
                select(AuditLog)
                .where(AuditLog.action.in_(actions), AuditLog.ts >= since)
                .order_by(AuditLog.ts.desc(), AuditLog.id.desc())
                .limit(12)
            )
        )

    def double_pay(self, day: dt.date) -> list[records.DoublePayDay]:
        return list(self.db.scalars(select(DoublePayDay).where(DoublePayDay.date == day)))

    def vip(self, emp_id: int, day: dt.date) -> records.VipDoublePay | None:
        return self.db.scalar(
            select(VipDoublePay).where(
                VipDoublePay.employee_id == emp_id, VipDoublePay.start_date <= day, VipDoublePay.end_date >= day
            )
        )


def engine_records(db: Session) -> EngineRecords:
    return SqlEngineRecords(db)
