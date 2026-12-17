"""Типы кадровых записей и операций в транзакции сотрудника."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol, TypedDict, Unpack

from app.core.operation import Commit
from app.core.principal import Principal


class Named(Protocol):
    id: int
    name: str


class Contact(Protocol):
    id: int
    name: str
    phone: str
    relation: str


@dataclass(frozen=True)
class ContactData:
    name: str
    phone: str
    relation: str


class Account(Protocol):
    id: int
    username: str
    role: str
    password_hash: str
    is_active: bool


class Employee(Protocol):
    id: int
    full_name: str
    short_name: str
    full_name_genitive: str
    position: str
    phone: str
    tab_number: str
    hired_at: dt.date | None
    emergency_name: str
    emergency_phone: str
    telegram: str
    email: str
    dismissed_at: dt.date | None
    nationality: str
    subdivision: str
    department_id: int | None
    schedule_group: str
    group_color: str
    schedule_pattern: str
    schedule_anchor: dt.date | None
    active: bool
    deleted_at: dt.date | None

    @property
    def user(self) -> Account | None: ...

    @property
    def display_name(self) -> str: ...
    @property
    def department(self) -> Named | None: ...
    @property
    def contacts(self) -> Sequence[Contact]: ...


class NewEmployee(TypedDict):
    full_name: str
    short_name: str
    full_name_genitive: str
    position: str
    phone: str
    tab_number: str
    hired_at: dt.date
    emergency_name: str
    emergency_phone: str
    telegram: str
    email: str
    nationality: str
    subdivision: str
    department_id: int | None
    schedule_group: str
    group_color: str
    schedule_pattern: str


class Position(Protocol):
    start_date: dt.date
    end_date: dt.date | None
    position: str


class Block(Protocol):
    start_date: dt.date
    end_date: dt.date | None
    group: str
    pattern: dict


class EmployeeStore[Periods, Cars](Protocol):
    """Связанные хранилища работают в одной транзакции с кадровыми записями."""

    @property
    def periods(self) -> Periods: ...
    @property
    def cars(self) -> Cars: ...
    def lock_access(self) -> None: ...
    def password_context(self) -> Commit: ...
    def transaction(self) -> AbstractContextManager[None]: ...
    def flush(self) -> None: ...
    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None: ...
    def check_access(self, principal: Principal, target: Account | None, role: str | None) -> None: ...
    def lock_account(self, user_id: int) -> None: ...
    def revoke_backup_codes(self, user_id: int) -> None: ...
    def revoke_sessions(self, user_id: int) -> None: ...
    def username_taken(self, username: str, exclude: int | None = None) -> bool: ...
    def add_user(self, username: str, password_hash: str, role: str, employee_id: int) -> None: ...

    def employee(self, employee_id: int) -> Employee | None: ...
    def employees(self, include_deleted: bool) -> Sequence[Employee]: ...
    def add_employee(self, **fields: Unpack[NewEmployee]) -> Employee: ...
    def replace_contacts(self, employee: Employee, contacts: list[ContactData]) -> None: ...
    def timesheet_history(self, employee: Employee) -> dict: ...
    def positions(self, employee_id: int) -> Sequence[Position]: ...
    def current_position(self, employee_id: int) -> Position | None: ...
    def add_position(self, employee_id: int, position: str, start: dt.date) -> None: ...
    def blocks(self, employee_id: int) -> Sequence[Block]: ...
    def open_block(self, employee_id: int) -> Block | None: ...
    def blocks_since(self, employee_id: int, since: dt.date) -> Sequence[Block]: ...
    def open_before(self, employee_id: int, since: dt.date) -> Block | None: ...
    def previous_block(self, employee_id: int, since: dt.date) -> Block | None: ...
    def add_block(self, employee_id: int, group: str, start: dt.date, pattern: dict) -> None: ...
    def delete_block(self, block: Block) -> None: ...

    def departments(self) -> Sequence[Named]: ...
    def department(self, department_id: int) -> Named | None: ...
    def department_taken(self, name: str, exclude: int | None = None) -> bool: ...
    def add_department(self, name: str) -> Named: ...
    def department_employees(self, department_id: int) -> Sequence[Employee]: ...
    def subdivisions(self) -> Sequence[Named]: ...
    def subdivision(self, subdivision_id: int) -> Named | None: ...
    def subdivision_taken(self, name: str, exclude: int | None = None) -> bool: ...
    def add_subdivision(self, name: str) -> Named: ...
    def subdivision_employees(self, name: str) -> Sequence[Employee]: ...
    def delete_entry(self, entry: Named) -> None: ...
