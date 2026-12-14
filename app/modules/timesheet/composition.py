"""Подключение расчётов к сессии запроса для Табеля и модулей-потребителей."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.modules.people.ports.employment import EmploymentStore

from .adapters.block_assignments import BlockIndex
from .adapters.factory import build_ports
from .adapters.sql_cycles import SqlScheduleConfig, lock_employee_inputs
from .adapters.sql_entries import SqlBankEntries
from .adapters.sql_screens import (
    day_code_colors,
    day_code_rows,
    emp_brief,
    period_employees,
)
from .application.engine_common import now_utc
from .ports.engine import EnginePorts
from .ports.grid import ScheduleConfig

__all__ = [
    "SqlBankEntries", "day_code_colors", "day_code_rows",
    "emp_brief", "engine_ports", "lock_employee_inputs", "period_employees",
    "employment_store", "schedule_config", "set_employment_store",
]


def engine_ports(db: Session, principal: Principal | None = None, now: dt.datetime | None = None) -> EnginePorts:
    """Единый момент для портов запроса и имя исполнителя для аудита закрытий."""
    return build_ports(db, now or now_utc(), getattr(principal, "name", "") if principal else "")


_periods: Callable[[Session], EmploymentStore]


def set_employment_store(factory: Callable[[Session], EmploymentStore]) -> None:
    global _periods
    _periods = factory


def employment_store(db: Session) -> EmploymentStore:
    """Периоды кадрового модуля в текущей операции табеля."""
    return _periods(db)


def schedule_config(db: Session, index: BlockIndex | None = None) -> ScheduleConfig:
    return SqlScheduleConfig(db, index)
