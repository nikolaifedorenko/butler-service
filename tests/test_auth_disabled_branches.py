"""Ветви входа и маски (access/application/auth.py): отключённая учётная запись —
отказ; вход и выход из маски без записи сессии — без её отзыва."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import Forbidden
from app.core.identity import User
from app.core.security import hash_password
from app.core.time import now
from app.modules.access.application import auth
from app.modules.people.models import Employee


def test_login_disabled_account_is_forbidden(db):
    user = User(username="off_" + uuid.uuid4().hex[:8], password_hash=hash_password("secret-off"),
                is_active=False)
    db.add(user)
    db.flush()
    try:
        with pytest.raises(Forbidden, match="отключена"):
            auth.login(db, "10.0.0.1", user.username, "secret-off")
    finally:
        db.rollback()


def test_impersonate_without_session_keeps_it(db):
    """Без записи сессии (session_id=None, factor_verified_at=now()) вход в маску сессию не отзывает."""
    admin = db.scalar(select(User).where(User.username == "admin"))
    employee = db.scalar(select(Employee).limit(1))
    principal = Principal(admin, None, session_id=None, factor_verified_at=now())
    out, _token = auth.impersonate(db, principal, employee.id)
    assert out.impersonated is True


def test_stop_impersonation_without_session_keeps_it(db):
    """Выход из маски без записи сессии — без её отзыва, сотрудник возвращается."""
    user = db.scalar(select(User).where(User.username == "ivanov"))
    employee = db.get(Employee, user.employee_id)
    principal = Principal(user, employee, True, session_id=None, factor_verified_at=now())
    out, _token = auth.stop_impersonation(db, principal)
    assert out.impersonated is False and out.employee is not None
