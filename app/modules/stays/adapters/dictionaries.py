"""Данные справочников бронирования в сессии операции."""
from __future__ import annotations

from contextlib import AbstractContextManager
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.dictionary import upsert_row
from app.modules.fund.application.fund import FundError, as_dict
from app.modules.people.models import Employee

from ..ports.dictionaries import EscortRecord, LabelRecord, Settings, StaffMember
from .orm import Escort, Label, Reservation, StaysSettings


class SqlStayCatalog:
    def __init__(self, db: Session) -> None:
        self.db = db

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None:
        audit(self.db, principal, action, target, payload)

    def flush(self) -> None:
        self.db.flush()

    def label_id(self, title: str) -> int | None:
        return self.db.scalar(select(Label.id).where(Label.title == title))

    def label(self, lid: int) -> LabelRecord | None:
        return self.db.get(Label, lid)

    def labels(self) -> list[LabelRecord]:
        return list(self.db.scalars(select(Label).order_by(Label.title)))

    def save_label(self, lid: int | None, data: dict, columns: tuple[str, ...]) -> tuple[LabelRecord, dict]:
        return upsert_row(self.db, Label, lid, data, columns, as_dict, FundError("Метка не найдена"))

    def label_used(self, lid: int) -> bool:
        return self.db.scalar(select(Reservation.id).where(Reservation.label_id == lid).limit(1)) is not None

    def delete_label(self, label: LabelRecord) -> None:
        self.db.delete(label)

    def employee_exists(self, employee_id: int) -> bool:
        return self.db.get(Employee, employee_id) is not None

    def names(self) -> dict[int, str]:
        return dict(self.db.execute(select(Employee.id, Employee.full_name)).all())

    def active_positions(self) -> list[tuple[int, str]]:
        stmt = select(Employee).where(Employee.active.is_(True))
        return [(e.id, e.position) for e in self.db.scalars(stmt)]

    def active_staff(self) -> list[StaffMember]:
        stmt = select(Employee).where(Employee.active.is_(True)).order_by(Employee.full_name)
        return [StaffMember(e.id, e.full_name, e.position) for e in self.db.scalars(stmt)]

    def escorts(self) -> list[EscortRecord]:
        return list(self.db.scalars(select(Escort)))

    def escort(self, employee_id: int) -> EscortRecord | None:
        return self.db.scalar(select(Escort).where(Escort.employee_id == employee_id))

    def add_escort(self, employee_id: int, active: bool) -> EscortRecord:
        row = Escort(employee_id=employee_id, active=active)
        self.db.add(row)
        return row

    def settings(self) -> Settings[Decimal] | None:
        return self.db.get(StaysSettings, 1)

    def new_settings(self) -> Settings[Decimal]:
        row = StaysSettings(id=1)
        self.db.add(row)
        return row
