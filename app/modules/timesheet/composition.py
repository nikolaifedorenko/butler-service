"""Подключение расчётов к сессии запроса для Табеля и модулей-потребителей."""
from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from app.core.auth import Principal

from .adapters.factory import build_ports
from .adapters.sql_cycles import lock_employee_inputs
from .adapters.sql_entries import SqlBankEntries
from .adapters.sql_screens import (
    SqlScreenReader,
    color_lookups,
    day_code_colors,
    day_code_rows,
    emp_brief,
    period_employees,
)
from .application.engine_common import now_utc
from .ports.engine import EnginePorts

__all__ = [
    "SqlBankEntries", "SqlScreenReader", "color_lookups", "day_code_colors", "day_code_rows",
    "emp_brief", "engine_ports", "lock_employee_inputs", "period_employees",
]


def engine_ports(db: Session, principal: Principal | None = None, now: dt.datetime | None = None) -> EnginePorts:
    """Единый момент для портов запроса и имя исполнителя для аудита закрытий."""
    return build_ports(db, now or now_utc(), getattr(principal, "name", "") if principal else "")
