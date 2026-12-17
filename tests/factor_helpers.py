"""Привязка тестового устройства и реальные коды на управляемых часах."""

from datetime import UTC, datetime
from unittest.mock import patch

import pyotp
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.identity import User, UserFactor
from app.modules.access.adapters.factors import FactorCrypto


def prepare(username: str, *, now: datetime | None = None) -> str:
    crypto = FactorCrypto(settings.factor_encryption_key)
    with SessionLocal.begin() as db:
        uid = db.scalar(select(User.id).where(User.username == username))
        row = db.get(UserFactor, uid)
        if not row:
            row = UserFactor(user_id=uid, secret=crypto.generate())
            db.add(row)
        return pyotp.TOTP(crypto.decrypt(row.secret)).at(now or datetime.now(UTC))


def login_with_factor(client, *, json=None, data=None, **kwargs):
    username = (json or data)["username"]
    prepare(username)
    with SessionLocal() as db:
        step = db.scalar(select(UserFactor.last_step).join(User).where(User.username == username))
    now = max(datetime.now(UTC), datetime.fromtimestamp(((step or 0) + 1) * 30, UTC))
    code = prepare(username, now=now)
    with patch("app.modules.access.application.factors.clock", return_value=now):
        if data:
            response = client.post("/api/auth/login-form", data=data, **kwargs)
        else:
            response = client.post("/api/auth/login", json=json, **kwargs)
        if response.status_code not in (200, 303) or "factor_challenge" not in response.cookies:
            return response
        verified = client.post(
            "/api/auth/factor/verify",
            json={"code": code},
            headers={"X-CSRF-Token": client.cookies.get("tt_csrf", "")},
        )
        return response if data and verified.status_code == 200 else verified


def next_code(username, monkeypatch):
    from app.modules.access.application import factors

    prepare(username)
    with SessionLocal() as db:
        step = db.scalar(select(UserFactor.last_step).join(User).where(User.username == username))
    now = max(datetime.now(UTC), datetime.fromtimestamp(((step or 0) + 1) * 30, UTC))
    monkeypatch.setattr(factors, "clock", lambda: now)
    return prepare(username, now=now)
