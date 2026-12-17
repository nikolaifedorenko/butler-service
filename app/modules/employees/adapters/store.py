"""Кадровые записи, учётные записи и история в сессии запроса."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from contextlib import AbstractContextManager
from typing import Unpack

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.access_lock import lock_access
from app.core.audit import audit
from app.core.auth import Principal
from app.core.auth_guards import can_manage_user
from app.core.db import transaction
from app.core.identity import FactorBackupCode, FactorChallenge, User
from app.core.sessions import block_access, revoke_user_sessions
from app.modules.cars.ports.store import CarAssignments
from app.modules.people.models import Department, EmergencyContact, Employee, PositionHistory, Subdivision
from app.modules.people.ports.employment import EmploymentStore
from app.modules.timesheet.application import employee_card
from app.modules.timesheet.composition import card_ports
from app.modules.timesheet.models import BlockAssignment
from app.modules.timesheet.ports.calculations import ClosingReader

from ..ports import store


class SqlEmployeeStore:
    def __init__(self, db: Session, periods: EmploymentStore, cars: CarAssignments,
                 closing: ClosingReader) -> None:
        self.db = db
        self.periods = periods
        self.cars = cars
        self.closing = closing

    def lock_access(self) -> None:
        lock_access(self.db)

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def flush(self) -> None:
        self.db.flush()

    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None:
        audit(self.db, principal, action, target, payload)

    def check_access(self, principal: Principal, target: store.Account | None, role: str | None) -> None:
        user = self.db.get_one(User, target.id) if target is not None else None
        can_manage_user(self.db, principal, user, role)

    def block_access(self,user_id:int,employee_id:int) -> None:
        block_access(self.db,user_id,employee_id)

    def lock_account(self, user_id: int) -> None:
        self.db.get_one(User, user_id, with_for_update={"key_share": True}, populate_existing=True)

    def revoke_backup_codes(self, user_id: int) -> None:
        self.db.execute(delete(FactorBackupCode).where(FactorBackupCode.user_id == user_id))

    def revoke_sessions(self, user_id: int) -> None:
        revoke_user_sessions(self.db, user_id)
        self.db.execute(delete(FactorChallenge).where(FactorChallenge.user_id == user_id))

    def username_taken(self, username: str, exclude: int | None = None) -> bool:
        stmt = select(User).where(User.username == username)
        if exclude is not None:
            stmt = stmt.where(User.id != exclude)
        return self.db.scalar(stmt) is not None

    def add_user(self, username: str, role: str, employee_id: int) -> None:
        self.db.add(User(username=username, role=role, employee_id=employee_id))

    def employee(self, employee_id: int) -> Employee | None:
        return self.db.get(Employee, employee_id)

    def employees(self, include_deleted: bool) -> Sequence[Employee]:
        stmt = (select(Employee)
                .options(joinedload(Employee.department), joinedload(Employee.user),
                         selectinload(Employee.contacts))
                .order_by(Employee.active.desc(), Employee.schedule_group, Employee.full_name))
        if not include_deleted:
            stmt = stmt.where(Employee.deleted_at.is_(None))
        return self.db.scalars(stmt).all()

    def add_employee(self, **fields: Unpack[store.NewEmployee]) -> Employee:
        emp = Employee(**fields)
        self.db.add(emp)
        return emp

    def replace_contacts(self, employee: store.Employee, contacts: list[store.ContactData]) -> None:
        emp = self.db.get_one(Employee, employee.id)
        for old in list(emp.contacts):
            self.db.delete(old)
        self.db.flush()
        for c in contacts:
            obj = EmergencyContact(employee_id=emp.id, name=c.name, phone=c.phone, relation=c.relation)
            self.db.add(obj)
            emp.contacts.append(obj)

    def timesheet_history(self, employee: store.Employee) -> dict:
        return employee_card.history(card_ports(self.db), employee, self.closing)

    def positions(self, employee_id: int) -> Sequence[PositionHistory]:
        return self.db.scalars(select(PositionHistory).where(PositionHistory.employee_id == employee_id)
                               .order_by(PositionHistory.start_date)).all()

    def current_position(self, employee_id: int) -> PositionHistory | None:
        return self.db.scalar(select(PositionHistory).where(
            PositionHistory.employee_id == employee_id, PositionHistory.end_date.is_(None)))

    def add_position(self, employee_id: int, position: str, start: dt.date) -> None:
        self.db.add(PositionHistory(employee_id=employee_id, position=position, start_date=start, end_date=None))

    def blocks(self, employee_id: int) -> Sequence[BlockAssignment]:
        return self.db.scalars(select(BlockAssignment).where(
            BlockAssignment.employee_id == employee_id).order_by(BlockAssignment.start_date)).all()

    def open_block(self, employee_id: int) -> BlockAssignment | None:
        return self.db.scalar(select(BlockAssignment).where(
            BlockAssignment.employee_id == employee_id, BlockAssignment.end_date.is_(None)
        ).order_by(BlockAssignment.start_date.desc()))

    def blocks_since(self, employee_id: int, since: dt.date) -> Sequence[BlockAssignment]:
        return self.db.scalars(select(BlockAssignment).where(
            BlockAssignment.employee_id == employee_id, BlockAssignment.start_date >= since)).all()

    def open_before(self, employee_id: int, since: dt.date) -> BlockAssignment | None:
        return self.db.scalar(select(BlockAssignment).where(
            BlockAssignment.employee_id == employee_id, BlockAssignment.start_date < since,
            BlockAssignment.end_date.is_(None)))

    def previous_block(self, employee_id: int, since: dt.date) -> BlockAssignment | None:
        return self.db.scalar(select(BlockAssignment).where(
            BlockAssignment.employee_id == employee_id,
            BlockAssignment.start_date < since).order_by(BlockAssignment.start_date.desc()))

    def add_block(self, employee_id: int, group: str, start: dt.date, pattern: dict) -> None:
        self.db.add(BlockAssignment(employee_id=employee_id, group=group, start_date=start,
                                    end_date=None, pattern=pattern))

    def delete_block(self, block: store.Block) -> None:
        self.db.delete(block)

    def departments(self) -> Sequence[Department]:
        return self.db.scalars(select(Department).order_by(Department.name)).all()

    def department(self, department_id: int) -> Department | None:
        return self.db.get(Department, department_id)

    def department_taken(self, name: str, exclude: int | None = None) -> bool:
        stmt = select(Department).where(Department.name == name)
        if exclude is not None:
            stmt = stmt.where(Department.id != exclude)
        return self.db.scalar(stmt) is not None

    def add_department(self, name: str) -> Department:
        obj = Department(name=name)
        self.db.add(obj)
        return obj

    def department_employees(self, department_id: int) -> Sequence[Employee]:
        return self.db.scalars(select(Employee).where(Employee.department_id == department_id)).all()

    def subdivisions(self) -> Sequence[Subdivision]:
        return self.db.scalars(select(Subdivision).order_by(Subdivision.name)).all()

    def subdivision(self, subdivision_id: int) -> Subdivision | None:
        return self.db.get(Subdivision, subdivision_id)

    def subdivision_taken(self, name: str, exclude: int | None = None) -> bool:
        stmt = select(Subdivision).where(Subdivision.name == name)
        if exclude is not None:
            stmt = stmt.where(Subdivision.id != exclude)
        return self.db.scalar(stmt) is not None

    def add_subdivision(self, name: str) -> Subdivision:
        obj = Subdivision(name=name)
        self.db.add(obj)
        return obj

    def subdivision_employees(self, name: str) -> Sequence[Employee]:
        return self.db.scalars(select(Employee).where(Employee.subdivision == name)).all()

    def delete_entry(self, entry: store.Named) -> None:
        self.db.delete(entry)
