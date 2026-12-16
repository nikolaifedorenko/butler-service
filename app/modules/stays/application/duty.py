"""Ручная смена из шахматки через порты Графика."""
from __future__ import annotations

import datetime as dt

from app.core.principal import Principal
from app.modules.timesheet.application.errors import ScheduleInputError

from ..ports.duty import ShiftWriter
from .reservations import ReservationInvalid


class CoverageForbidden(ReservationInvalid):
    """Нет нужного права → 403."""

    status_code = 403


def add_shift(writer: ShiftWriter, perms: set[str], employee_id: int, day: dt.date, shift_type_id: int,
              principal: Principal) -> list[tuple[dt.datetime, dt.datetime]]:
    """«Добавить смену в График» (§5): ручная смена Графика через его же прикладной слой;
    Табель не меняется. Нужны stays.assign и право на правку Графика."""
    if "schedule.edit" not in perms:
        raise CoverageForbidden("Нужно право на правку Графика")
    plan = writer.plan(principal, employee_id, day, shift_type_id)
    if plan is None or plan.kind != "work":
        raise ReservationInvalid("Смена словаря не найдена")
    plan.lock_employee()
    if plan.on_shift():
        raise ReservationInvalid("У сотрудника уже есть смена в этот день")
    try:
        return plan.add_preset()
    except ScheduleInputError as e:
        raise ReservationInvalid(str(e)) from e
