import secrets

from argon2 import PasswordHasher

from app.core.identity import User

URL = "/api/access/password-policy"


def test_policy_access(admin_client):
    response = admin_client.get(URL)
    assert response.status_code == 200
    policy = response.json()
    assert policy["min_length"] == 12
    for bad in (
        {},
        dict(policy, extra=1),
        dict(policy, min_length=129),
        dict(policy, history_count=-1),
        dict(policy, max_age_days=0),
    ):
        assert admin_client.put(URL, json=bad).status_code == 422
    assert admin_client.put(URL, json=policy).json() == policy


def test_legacy_login_and_rehash(client, db):
    password = " a "
    original = PasswordHasher(time_cost=1).hash(password)
    user = User(username="legacy_short", password_hash=original)
    db.add(user)
    db.commit()
    changed = user.password_changed_at
    from tests.factor_helpers import prepare
    prepare(user.username)
    payload = {"username": user.username, "password": password}
    assert client.post("/api/auth/login", json=payload).status_code == 200
    db.refresh(user)
    assert user.password_changed_at == changed and user.password_hash != original
    assert client.post("/api/auth/login-form", data=payload, follow_redirects=False).is_redirect


def test_only_invitation_can_set_employee_password(admin_client):
    payload = {"full_name": "Проверка Пароля", "username": "policy_check", "role": "employee"}
    for n in [11, 12]:
        body = dict(payload, password=secrets.token_hex()[:n])
        assert admin_client.post("/api/employees", json=body).status_code == 422
    uid = admin_client.post("/api/employees", json=payload).json()["id"]
    assert admin_client.put(f"/api/employees/{uid}", json=body).status_code == 422
    response = admin_client.post("/api/auth/invitations",
                                 json={"employee_id": uid, "identity_checked": True, "personal": True})
    assert response.status_code == 200
    grant = response.json()
    for n, status in ((11, 422), (12, 200)):
        activation = {"token": grant["token"], "code": grant["code"], "password": secrets.token_hex()[:n]}
        assert admin_client.post("/api/auth/invitations/activate", json=activation).status_code == status


def test_validation_errors_do_not_echo_credentials(client):
    value = secrets.token_hex()
    for body in ({"password": value}, {"username": "x", "password": [value]}):
        response = client.post("/api/auth/login", json=body)
        assert response.status_code == 422
        assert value not in response.text
