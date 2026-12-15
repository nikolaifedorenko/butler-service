"""Запись Табеля и аудит в одной сессии. Фиксация только при выходе из транзакции."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from functools import partial

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.modules.people.application import employed_on, periods_of
from app.modules.people.models import Employee
from app.modules.people.ports.employment import EmploymentStore

from ..domain.settings.types import Settings
from ..domain.types.entities import Period
from ..ports.engine import EnginePorts
from ..ports.screens import Cell
from ..ports.tabel import CycleBatch, Worker
from .factory import build_ports
from .orm import TabelDay
from .sql_cycles import SqlCycleBatch, load_base_config, lock_employee_inputs
from .sql_screens import period_employees
from .sql_settings import SqlSettingsAdapter


def worker(e: Employee) -> Worker:
    return Worker(e.id, e.display_name, e.schedule_group or "")


class SqlTabelStore:
    def __init__(self, db: Session, people: EmploymentStore) -> None:
        self.db = db
        self.people = people

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def engine(self, principal: Principal, at: dt.datetime) -> EnginePorts:
        return build_ports(self.db, at, principal.name)

    def settings(self, period: Period) -> Settings:
        return SqlSettingsAdapter(self.db).load(period)

    def lock_inputs(self, employee_ids: Iterable[int]) -> None:
        lock_employee_inputs(self.db, employee_ids)

    def locked_employees(self, period: Period, employee_ids: list[int] | None) -> list[Worker]:
        employees = period_employees(self.db, period.start, period.end, employee_ids, for_update=True)
        return [worker(emp) for emp in employees]

    def set_note(self, employee_id: int, day: dt.date, note: str) -> None:
        row = self.db.scalar(select(TabelDay).where(TabelDay.employee_id == employee_id, TabelDay.date == day))
        if row is not None and note:
            row.note = note

    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None:
        audit(self.db, principal, action, target, payload)

    def covered(self, ids: list[int], period: Period) -> set[tuple[int, dt.date]]:
        rows = self.db.execute(select(TabelDay.employee_id, TabelDay.date).where(
            TabelDay.employee_id.in_(ids), TabelDay.date >= period.start, TabelDay.date <= period.end))
        return {(eid, day) for eid, day in rows}

    def clear_manual(self, ids: list[int], period: Period) -> list[Cell]:
        manual = list(self.db.scalars(select(TabelDay).where(
            TabelDay.employee_id.in_(ids), TabelDay.date >= period.start, TabelDay.date <= period.end,
            TabelDay.source == "manual"))) if ids else []
        cleared = [Cell(r.employee_id, r.date, r.code, r.plan_minutes, r.source, r.note) for r in manual]
        for row in manual:
            self.db.delete(row)
        return cleared

    def base_config(self) -> dict:
        return load_base_config(self.db)

    def employment(self, employee_id: int) -> Callable[[dt.date], bool]:
        return partial(employed_on, periods_of(self.people, employee_id))

    def cycles(self, ids: list[int], first: dt.date, last: dt.date) -> CycleBatch:
        return SqlCycleBatch(self.db, ids, first, last)

    def flush(self) -> None:
        self.db.flush()
