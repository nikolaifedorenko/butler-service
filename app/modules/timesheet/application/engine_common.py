"""Мост interface-слоя к движку v7.1 (application-слой модуля timesheet):
композиция портов (composition root — `now` снимается здесь и передаётся
параметром, v7.1/F-15), сотрудники периода, лёгкие сводки для экранов отметок
(БЕЗ тяжёлого конвейера — 16.1 п.2: settle()/evaluate_flags() запускает только
вкладка «Управленческий табель»). Тексты ошибок — в application/texts.py (error_text)."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.people.application import Employee

from ..adapters.factory import build_ports
from ..adapters.orm import PeriodClosing
from ..adapters.sql_screens import color_lookups, day_code_colors, day_code_rows, emp_brief, period_employees
from ..domain.types.entities import Period
from .screen_values import covers_window, no_employee, pick_cell_color

# Уже перенесённые функции доступны здесь для остальных экранов до их перехода на порты.
__all__ = [
    "color_lookups", "covers_window", "day_code_colors", "day_code_rows", "emp_brief", "engine_ports",
    "last_closed_bank", "lock_employee_inputs", "no_employee", "now_utc", "period_employees", "pick_cell_color",
]


def now_utc() -> dt.datetime:
    """Системное время в composition root (7.1, v7.1/F-15): передаётся в use case'ы."""
    return dt.datetime.now(dt.UTC)


def engine_ports(db: Session, principal=None, now: dt.datetime | None = None):
    """Порты движка для одного запроса; actor — имя пользователя для аудита закрытий."""
    return build_ports(db, now or now_utc(),
                       getattr(principal, "name", "") if principal else "")


def lock_employee_inputs(db: Session, employee_ids: Iterable[int]) -> None:
    """Массовые правки блокируют сотрудников в одном порядке, до чтения входа."""
    ids = set(employee_ids)
    if ids:
        db.execute(select(Employee.id).where(Employee.id.in_(ids))
                   .order_by(Employee.id).with_for_update()).all()


def last_closed_bank(db: Session, emp_id: int) -> tuple[float | None, Period | None]:
    """Банк последнего закрытого периода — чтение из хранилища БЕЗ домена
    (RUL-CLOSED-PERIOD-IMMUTABLE): «сейчас» банк показывается только закрытым итогом."""
    row = db.scalar(select(PeriodClosing).where(PeriodClosing.employee_id == emp_id)
                    .order_by(PeriodClosing.period_end.desc()).limit(1))
    if row is None:
        return None, None
    return round(row.closing_bank_minutes / 60, 2), Period(row.period_start, row.period_end)
