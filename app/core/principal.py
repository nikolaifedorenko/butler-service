"""Контекст действия и используемые им поля пользователя и сотрудника."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol

from .roles import ROLE_ADMIN, ROLE_EMPLOYEE, ROLE_MANAGER, ROLE_SUPERVISOR


class Account(Protocol):
    """Хеш меняется при смене пароля в транзакции текущей сессии."""

    @property
    def id(self) -> int: ...
    @property
    def username(self) -> str: ...
    @property
    def role(self) -> str: ...
    @property
    def employee_id(self) -> int | None: ...
    @property
    def is_active(self) -> bool: ...
    password_hash: str | None


class StaffMember(Protocol):
    """Для отметок нужны также даты работы из карточки сотрудника."""

    id: int
    hired_at: dt.date | None
    dismissed_at: dt.date | None
    active: bool

    @property
    def deleted_at(self) -> dt.date | None: ...
    @property
    def full_name(self) -> str: ...
    @property
    def display_name(self) -> str: ...


@dataclass
class Principal:
    user: Account
    employee: StaffMember | None
    impersonated: bool = False
    session_id: int | None = None   # запись user_sessions, по которой вошли (None — Principal собран не из cookie)
    # права, проверенные гейтом require_perm, — для чтений в том же запросе; пусто — гейт не проходили
    gate_permissions: set[str] = field(default_factory=set)
    auth_context: str | None = None
    factor_verified_at: dt.datetime | None = None
    gate_role: str | None = None  # код роли для матриц, заполняется require_perm

    @property
    def role(self) -> str:
        # в режиме «смотрю как сотрудник» права — ровно как у сотрудника
        return ROLE_EMPLOYEE if self.impersonated else self.user.role

    @property
    def is_manager(self) -> bool:
        return self.role in (ROLE_ADMIN, ROLE_MANAGER, ROLE_SUPERVISOR)

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def name(self) -> str:
        if self.employee:
            return self.employee.full_name
        return self.user.username

    @property
    def actor_label(self) -> str:
        """Автор действия для журналов и историй: «как сотрудник» — кто вошёл на самом деле
        (действовать в этом режиме можно, но с пометкой)."""
        return f"{self.user.username} → как {self.name}" if self.impersonated else self.name

    def to_dict(self) -> dict:
        return {
            "id": self.user.id,
            "username": self.user.username,
            "role": self.role,
            "name": self.name,
            "employee_id": self.employee.id if self.employee else None,
            "impersonated": self.impersonated,
        }


@dataclass(frozen=True)
class SessionLimitReached:
    token: str = field(repr=False)
    sessions: list[dict]
    remaining_seconds: int
