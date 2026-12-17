import secrets
from datetime import UTC, datetime

import pyotp

from app.core.identity import User
from app.modules.access.application.factors import begin_enrollment


def test_enroll_employee(db, client, monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr("app.modules.access.application.factors.clock", lambda: now)
    user = User(username=secrets.token_hex(10), password_hash="!")
    db.add(user)
    db.flush()
    token = begin_enrollment(db, user.id, now)
    db.commit()
    client.cookies.set("factor_challenge", token)
    setup = client.post("/api/auth/factor/setup")
    assert setup.status_code == 200
    key = setup.json()["manual_key"]
    assert "<svg" in setup.json()["qr_svg"]
    assert client.post("/api/auth/factor/confirm", json={"code": "bad"}).status_code == 401
    code = pyotp.TOTP(key).at(now)
    result = client.post("/api/auth/factor/confirm", json={"code": code})
    assert result.json() == {"next": "login"}
    import pytest

    from app.core.errors import Forbidden
    from app.modules.access.application.factors import rotate_backup_codes

    with pytest.raises(Forbidden):
        begin_enrollment(db, user.id, now)
    with pytest.raises(Forbidden):
        rotate_backup_codes(db, user.id, now)
    user.is_active = False
    db.commit()
    with pytest.raises(Forbidden):
        begin_enrollment(db, user.id, now)
    db.rollback()
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/factor/confirm", json={"code": code}).status_code == 401


def test_setup_requires_live_grant(db, client, monkeypatch):
    from datetime import timedelta

    from app.modules.access.application import factors

    now = datetime.now(UTC)
    monkeypatch.setattr(factors, "clock", lambda: now)
    user = User(username=secrets.token_hex(12), password_hash="!")
    db.add(user)
    db.flush()
    token = begin_enrollment(db, user.id, now)
    db.commit()
    client.cookies.set("factor_challenge", token)
    assert client.post("/api/auth/factor/confirm", json={"code": "x"}).status_code == 401
    first = client.post("/api/auth/factor/setup").json()
    now += timedelta(seconds=299)
    assert client.post("/api/auth/factor/setup").json() == first
    now += timedelta(seconds=1)
    assert client.post("/api/auth/factor/setup").status_code == 401
    factors.invalidate_pending(db, user.id)
    db.commit()
    assert client.get("/api/auth/factor/status").status_code == 401
