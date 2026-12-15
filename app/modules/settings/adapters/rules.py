"""Правила и счётчики в сессии запроса."""

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.identity import User
from app.core.settings_store import Setting
from app.modules.people.models import Employee
from app.modules.timesheet.models import (
    EngineSettingsVersion,
    PeriodClosing,
    Punch,
    ScheduleShift,
    TabelDay,
    base_version,
)

from ..ports.rules import RuleStore, Version


class SqlRules:
    def __init__(self, db: Session) -> None:
        self.db = db

    def current(self, on: dt.date) -> Version | None:
        return base_version(self.db, on)

    def upcoming(self, today: dt.date) -> list[Version]:
        return list(
            self.db.scalars(
                select(EngineSettingsVersion)
                .where(EngineSettingsVersion.valid_from > today)
                .order_by(EngineSettingsVersion.valid_from, EngineSettingsVersion.id)
            )
        )

    def counts(self) -> dict[str, int]:
        return {
            "employees": self.db.scalar(select(func.count(Employee.id)).where(Employee.active.is_(True))) or 0,
            "users": self.db.scalar(select(func.count(User.id))) or 0,
            "schedule_shifts": self.db.scalar(select(func.count(ScheduleShift.id))) or 0,
            "punches": self.db.scalar(select(func.count(Punch.id))) or 0,
            "tabel_days": self.db.scalar(select(func.count(TabelDay.id))) or 0,
            "period_closings": self.db.scalar(select(func.count(PeriodClosing.id))) or 0,
        }

    def put(self, key: str, value: str, description: str) -> None:
        setting = self.db.get(Setting, key)
        if setting is None:
            self.db.add(Setting(key=key, value=value, description=description))
        else:
            setting.value = value

    def flush(self) -> None:
        self.db.flush()


def rule_store(db: Session) -> RuleStore:
    return SqlRules(db)
