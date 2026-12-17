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
    code = pyotp.TOTP(key).at(now)
    result = client.post("/api/auth/factor/confirm", json={"code": code})
    assert result.json() == {"next": "login"}
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/factor/confirm", json={"code": code}).status_code == 401
