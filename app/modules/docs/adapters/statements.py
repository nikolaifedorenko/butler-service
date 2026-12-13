"""Заявления в сессии запроса. Транзакцию и момент записи аудита выбирает сценарий."""
from __future__ import annotations

from contextlib import AbstractContextManager

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.settings_store import Setting
from app.modules.people.application import Employee
from app.modules.timesheet.application.catalog import ShiftType

from ..ports.statements import EmployeeDetails, Kind
from .orm import StatementKind


def _kind(row: StatementKind) -> Kind:
    return Kind(row.id, row.code, row.name, row.text, row.builtin, row.active, row.sort_order)


class SqlStatementStore:
    def __init__(self, db: Session) -> None:
        self.db = db
        # Сохраняем загруженную для правки строку до записи без повторного SELECT.
        self._loaded: dict[int, StatementKind] = {}

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def flush(self) -> None:
        self.db.flush()

    def audit(self, principal: Principal, action: str, code: str, payload: dict[str, object]) -> None:
        audit(self.db, principal, action, code, payload)

    def template_values(self, keys: tuple[str, ...]) -> dict[str, str]:
        return {s.key: s.value for s in self.db.scalars(select(Setting).where(Setting.key.in_(keys)))}

    def write_template_values(self, values: dict[str, str]) -> None:
        for key, value in values.items():
            row = self.db.get(Setting, key)
            if row is None:
                row = Setting(key=key, description="Шаблон документа")
                self.db.add(row)
            row.value = value
        self.db.flush()

    def kind_exists(self, code: str) -> bool:
        return self.db.scalar(select(StatementKind.id).where(StatementKind.code == code)) is not None

    def kinds(self) -> list[Kind]:
        query = select(StatementKind).order_by(StatementKind.sort_order, StatementKind.name)
        return [_kind(row) for row in self.db.scalars(query)]

    def by_code(self, code: str) -> Kind | None:
        row = self.db.scalar(select(StatementKind).where(StatementKind.code == code))
        return _kind(row) if row is not None else None

    def by_id(self, kind_id: int) -> Kind | None:
        row = self.db.get(StatementKind, kind_id)
        if row is None:
            return None
        self._loaded[kind_id] = row
        return _kind(row)

    def code_by_id(self, kind_id: int) -> str | None:
        return self.db.scalar(select(StatementKind.code).where(StatementKind.id == kind_id))

    def create(self, code: str, name: str, text: str) -> Kind:
        row = StatementKind(code=code, name=name, text=text)
        self.db.add(row)
        self.db.flush()
        return _kind(row)

    def update(self, kind: Kind) -> None:
        row = self._loaded[kind.id]
        row.name, row.text = kind.name, kind.text
        row.active, row.sort_order = kind.active, kind.sort_order

    def clear_shifts(self, code: str) -> list[str]:
        shifts = self.db.scalars(select(ShiftType).where(ShiftType.doc_type == code)).all()
        for shift in shifts:
            shift.doc_type = ""
        return [shift.code for shift in shifts]

    def delete(self, kind_id: int) -> None:
        self.db.delete(self._loaded[kind_id])

    def employee(self, employee_id: int) -> EmployeeDetails | None:
        e = self.db.get(Employee, employee_id)
        if e is None:
            return None
        return EmployeeDetails(
            id=e.id, full_name=e.full_name, short_name=e.short_name, full_name_genitive=e.full_name_genitive,
            position=e.position, tab_number=e.tab_number, schedule_group=e.schedule_group, phone=e.phone,
            telegram=e.telegram, email=e.email, emergency_name=e.emergency_name, emergency_phone=e.emergency_phone,
            nationality=e.nationality, subdivision=e.subdivision,
            department_name=e.department.name if e.department is not None else "",
        )
