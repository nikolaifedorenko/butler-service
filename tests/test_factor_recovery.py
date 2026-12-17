from app.bootstrap.owner import main


def test_requires_tty(monkeypatch):
    import pytest

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit):
        main(["activate"])


def test_backup_replacement(client, db, monkeypatch):
    import secrets
    from datetime import UTC, datetime, timedelta

    import pyotp

    from app.core.identity import User
    from app.core.security import hash_password
    from app.modules.access.application import factors
    from tests.conftest import DEMO_PASSWORD

    now = datetime.now(UTC)
    monkeypatch.setattr(factors, "clock", lambda: now)
    username = secrets.token_hex(10)
    user = User(username=username, role="admin", password_hash=hash_password(DEMO_PASSWORD))
    db.add(user)
    db.flush()
    token = factors.begin_enrollment(db, user.id, now)
    db.commit()
    client.cookies.set("factor_challenge", token, domain="testserver.local")

    def post(action, code=None):
        return client.post("/api/auth/factor/" + action, json={"code": code} if code else None)

    def confirm():
        key = post("setup").json()["manual_key"]
        codes = post("confirm", pyotp.TOTP(key).at(now)).json()["backup_codes"]
        assert len(set(codes)) == 10
        assert post("setup").status_code == 401
        return codes

    codes = confirm()
    assert post("backup", codes[0]).status_code == 401
    assert client.post("/api/auth/login", json={"username": username, "password": DEMO_PASSWORD}).status_code == 200
    assert post("backup", codes[0]).status_code == 200
    now += timedelta(seconds=299)
    assert client.get("/api/auth/factor/status").json() == {"next": "setup"}
    assert confirm() != codes
    assert client.post("/api/auth/login", json={"username": username, "password": DEMO_PASSWORD}).status_code == 200
    assert post("backup", codes[1]).status_code == 401
