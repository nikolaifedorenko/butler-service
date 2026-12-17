"""Хранение попыток входа и сеансов. Аудит работает в транзакции вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.auth_guards import assignable_roles, can_manage_user, roles_catalog
from app.core.db import transaction
from app.core.identity import LoginAttempt, User
from app.core.permissions import principal_permissions
from app.core.sessions import open_session, revoke_session, revoke_user_sessions
from app.modules.people.models import Employee


class SqlAuthStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None:
        audit(self.db, principal, action, target, payload)

    def attempt_limits(self) -> tuple[int,int]:
        from app.core.sessions import limits
        row=limits(self.db)
        return row.pair_attempts,row.ip_attempts

    def attempts(self, since: dt.datetime, key: str) -> int:
        return self.db.scalar(select(func.count()).select_from(LoginAttempt).where(
            LoginAttempt.ts >= since, LoginAttempt.key == key)) or 0

    def ip_attempts(self, since: dt.datetime, ip: str) -> int:
        return self.db.scalar(select(func.count()).select_from(LoginAttempt).where(
            LoginAttempt.ts >= since, LoginAttempt.key.like(f"ip:{ip}|%"))) or 0

    def record_failure(self, since: dt.datetime, key: str) -> None:
        self.db.execute(delete(LoginAttempt).where(LoginAttempt.ts < since))
        self.db.add(LoginAttempt(key=key))

    def clear_failures(self, key: str) -> None:
        self.db.execute(delete(LoginAttempt).where(LoginAttempt.key == key))

    def candidate(self, username: str) -> Principal | None:
        user = self.db.scalar(select(User).where(User.username == username).with_for_update(key_share=True))
        return Principal(user, None) if user else None

    def employee(self, employee_id: int) -> Employee | None:
        return self.db.get(Employee, employee_id)

    def check_target(self, principal: Principal, employee_id: int) -> None:
        can_manage_user(self.db, principal, self.db.scalar(select(User).where(User.employee_id == employee_id)))

    def issue(self, principal: Principal, *, verified_at: dt.datetime) -> str:
        return open_session(self.db, principal.user, principal.employee.id if principal.employee else None,
                            principal.impersonated, verified_at=verified_at)

    def revoke_all(self, user_id: int) -> None:
        revoke_user_sessions(self.db, user_id)

    def revoke(self, session_id: int) -> None:
        revoke_session(self.db, session_id)

    def permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self.db, principal)

    def roles(self) -> list[tuple[str, str]]:
        return [(r.code, r.title) for r in roles_catalog(self.db)]

    def assignable(self, principal: Principal) -> list[str]:
        return assignable_roles(self.db, principal)
