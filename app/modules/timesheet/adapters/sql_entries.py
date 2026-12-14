"""Сессия корректировок банка часов и последний закрытый итог сотрудника."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager
from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import lock_employee, transaction
from app.modules.people.application import Employee

from ..domain.types.entities import Period
from ..ports.calculations import NewAdjustment
from ..ports.engine import EnginePorts
from .factory import build_ports
from .orm import BankAdjustment, PeriodClosing


class SqlBankEntries:
    def __init__(self, db: Session) -> None:
        self.db = db

    def last_closing(self, employee_id: int) -> tuple[int, Period] | None:
        row = self.db.scalar(select(PeriodClosing).where(PeriodClosing.employee_id == employee_id)
                             .order_by(PeriodClosing.period_end.desc()).limit(1))
        if row is None:
            return None
        return row.closing_bank_minutes, Period(row.period_start, row.period_end)

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def employee_exists(self, employee_id: int) -> bool:
        return self.db.get(Employee, employee_id) is not None

    def engine(self, principal: Principal, now: dt.datetime) -> EnginePorts:
        return build_ports(self.db, now, principal.name)

    def lock(self, employee_id: int) -> None:
        lock_employee(self.db, employee_id)

    def add(self, data: NewAdjustment) -> BankAdjustment:
        row = BankAdjustment(**asdict(data))
        self.db.add(row)
        return row

    def find(self, adjustment_id: int) -> BankAdjustment | None:
        # Другая транзакция могла отменить уже прочитанную корректировку, пока ждали сотрудника.
        return self.db.get(BankAdjustment, adjustment_id, populate_existing=True)

    def delete(self, row: BankAdjustment) -> None:
        self.db.delete(row)

    def audit(self, principal: Principal, action: str, target: str, data: dict) -> None:
        audit(self.db, principal, action, target, data)

    def flush(self) -> None:
        self.db.flush()
