from tests.conftest import ADMIN_PASSWORD, DEMO_PASSWORD


def test_two_steps(client, monkeypatch):

    from tests.factor_helpers import next_code

    code = next_code("admin", monkeypatch)
    login = client.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    assert login.json() == {"next": "verify"}
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/factor/verify", json={"code": code}).status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_retry_after_password(client, monkeypatch):
    import secrets
    from datetime import UTC, datetime, timedelta

    from app.core.db import SessionLocal
    from app.core.identity import User
    from app.core.security import hash_password
    from app.modules.access.application import factors
    from tests.factor_helpers import prepare

    username = secrets.token_hex(10)
    with SessionLocal.begin() as db:
        db.add(User(username=username, password_hash=hash_password(DEMO_PASSWORD)))
    now = datetime.now(UTC)
    monkeypatch.setattr(factors, "clock", lambda: now)
    prepare(username)

    def enter():
        return client.post("/api/auth/login", json={"username": username, "password": DEMO_PASSWORD})

    def check(code):
        return client.post("/api/auth/factor/verify", json={"code": code})

    assert enter().status_code == 200
    for _ in range(5):
        assert check("bad").status_code == 401
    assert enter().status_code == 200
    assert check(prepare(username, now=now)).status_code == 429
    assert client.post("/api/auth/factor/backup", json={"code": "bad"}).status_code == 403
    now += timedelta(seconds=300)
    assert check("bad").status_code == 401
    assert enter().status_code == 200
    assert check(prepare(username, now=now)).status_code == 200


def test_parallel_login(client, app_stack, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient

    from tests.factor_helpers import next_code

    code = next_code("smirnov", monkeypatch)
    assert client.post("/api/auth/login", json={"username": "smirnov", "password": DEMO_PASSWORD}).status_code == 200
    token = client.cookies["factor_challenge"]

    def submit(_):
        c = TestClient(app_stack["app"])
        c.cookies.set("factor_challenge", token)
        return c.post("/api/auth/factor/verify", json={"code": code}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, range(2))) == [200, 401]


def test_code_validation_is_private(client):
    import secrets

    secret = secrets.token_urlsafe(20)
    for body in ({}, {"code": None}, {"code": ""}, {"code": secret, "extra": secret}, {"code": [secret]}):
        response = client.post("/api/auth/factor/verify", json=body)
        assert response.status_code == 422
        assert secret not in response.text
        assert response.headers["cache-control"] == "no-store"


def test_expired_password(client, db, monkeypatch):
    import secrets
    from datetime import UTC, datetime, timedelta

    from app.core.identity import PasswordPolicyRow, User
    from app.core.security import hash_password, verify_password
    from app.modules.access.application import factors
    from tests.factor_helpers import prepare

    now = datetime.now(UTC)
    monkeypatch.setattr(factors, "clock", lambda: now)
    username = secrets.token_hex(12)
    user = User(
        username=username, password_hash=hash_password(DEMO_PASSWORD), password_changed_at=now - timedelta(days=2)
    )
    policy = db.get_one(PasswordPolicyRow, 1)
    previous = policy.max_age_days
    policy.max_age_days = 1
    db.add(user)
    db.commit()
    try:
        payload = {"username": username, "password": DEMO_PASSWORD}
        assert client.post("/api/auth/login", json=payload).status_code == 403
        code = prepare(username, now=now)
        assert client.post("/api/auth/login", json=payload).json() == {"next": "verify"}
        assert client.post("/api/auth/factor/verify", json={"code": code}).json() == {"next": "change_password"}
        assert client.get("/api/auth/me").status_code == 401
        assert client.post("/api/auth/factor/setup").status_code == 401
        new = secrets.token_hex(16)
        assert client.post("/api/auth/factor/password", json={"new_password": new}).json() == {"next": "login"}
        db.refresh(user)
        assert verify_password(new, user.password_hash)
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/auth/factor/status").status_code == 401
    finally:
        policy.max_age_days = previous
        db.commit()


def test_impersonation_security(admin_client):
    target = next(x["id"] for x in admin_client.get("/api/employees").json() if x.get("username") == "ivanov")
    assert admin_client.post("/api/auth/impersonate", json={"employee_id": target}).status_code == 200
    assert admin_client.post("/api/auth/factor/backup/rotate", json={"code": "123456"}).status_code == 403
    assert (
        admin_client.post("/api/auth/change-password", json={"old_password": "x", "new_password": "y"}).status_code
        == 403
    )
