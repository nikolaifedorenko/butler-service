"""DutyPort поверх публичного запроса Графика (timesheet.application.roster)."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.permissions import principal_permissions
from app.modules.timesheet.application import schedule_view
from app.modules.timesheet.application.catalog import ShiftType
from app.modules.timesheet.application.roster import roster
from app.modules.timesheet.composition import engine_ports
from app.modules.timesheet.ports.engine import EnginePorts

from ..ports.duty import DutyDay


class TimesheetDuty:
    def __init__(self, db: Session):
        self.db = db

    def duty(self, employee_ids: Sequence[int], first: dt.date, last: dt.date) -> dict[tuple[int, dt.date], DutyDay]:
        got = roster(list(employee_ids), first, last, engine_ports(self.db))
        return {k: DutyDay(v.on_shift, v.tabel_code, v.absence_minutes > 0) for k, v in got.items()}

    def plan(self, principal: Principal, employee_id: int, day: dt.date, shift_type_id: int) -> _ShiftPlan | None:
        preset = self.db.get(ShiftType, shift_type_id)
        if preset is None:
            return None
        return _ShiftPlan(employee_id, day, preset, engine_ports(self.db, principal))

    def permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self.db, principal)


@dataclass(frozen=True)
class _ShiftPlan:
    employee_id: int
    day: dt.date
    preset: ShiftType
    ports: EnginePorts

    @property
    def kind(self) -> str:
        return self.preset.kind

    def lock_employee(self) -> None:
        self.ports.store.lock_employee(str(self.employee_id))

    def on_shift(self) -> bool:
        current = roster([self.employee_id], self.day, self.day, self.ports).get((self.employee_id, self.day))
        return current is not None and current.on_shift

    def add_preset(self) -> list[tuple[dt.datetime, dt.datetime]]:
        shifts = schedule_view.add_preset_shift(str(self.employee_id), self.day, self.preset, self.ports)
        return [(s.start_utc, s.end_utc) for s in shifts]
