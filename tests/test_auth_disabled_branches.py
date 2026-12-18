"""Блокировка учётной записи и запрет смены режима после отзыва исходного сеанса."""


from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import Forbidden
from app.core.identity import User
from app.core.security import hash_password
from app.modules.access.application import auth
from app.modules.people.models import Employee


def test_login_disabled_account_is_forbidden(db):
    user = User(username="off_" + uuid.uuid4().hex[:8], password_hash=hash_password("secret-off"), is_active=False)
    db.add(user)
    db.flush()
    try:
        with pytest.raises(Forbidden, match="отключена"):
            auth.login(db, "10.0.0.1", user.username, "secret-off")
    finally:
        db.rollback()


@pytest.mark.parametrize("impersonated", [False, True])
@pytest.mark.parametrize("reason", ["missing", "revoked", "expired", "unverified", "inactive"])
def test_mode_switch_requires_current_session(db, app_stack, impersonated, reason):
    """Запрос загрузил principal до того, как другой процесс отозвал сеанс."""
    from datetime import timedelta

    from app.core.errors import Unauthorized
    from app.core.identity import UserSession
    from app.core.sessions import find_session, open_session
    from app.core.time import now

    admin = User(username=uuid.uuid4().hex, role="admin", password_hash="!")
    db.add(admin)
    db.flush()
    employee = db.scalar(select(Employee).where(Employee.active.is_(True)).limit(1))
    token = open_session(db, admin, employee.id if impersonated else None, impersonated, verified_at=now())
    db.commit()
    row = find_session(db, token)
    session_id = row.id
    principal = Principal(
        admin,
        employee if impersonated else None,
        impersonated,
        session_id=None if reason == "missing" else row.id,
        factor_verified_at=row.factor_verified_at,
    )
    with app_stack["SessionLocal"].begin() as other:
        source = other.get(UserSession, row.id)
        if reason == "revoked":
            other.delete(source)
        elif reason == "expired":
            source.expires_at = now() - timedelta(seconds=1)
        elif reason == "unverified":
            source.factor_verified_at = None
        elif reason == "inactive":
            other.get(User, admin.id).is_active = False
    with pytest.raises(Unauthorized):
        if impersonated:
            auth.stop_impersonation(db, principal)
        else:
            auth.impersonate(db, principal, employee.id)
    assert not db.scalars(select(UserSession).where(UserSession.user_id == admin.id, UserSession.id != session_id)).all()
