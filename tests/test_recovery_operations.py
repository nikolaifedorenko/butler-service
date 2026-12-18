"""Сквозные проверки восстановления. Транспорт заменён на приёмник в памяти."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.core.identity import SecurityContact, SecurityGrant, User, UserSession
from app.core.principal import Principal, SessionLimitReached
from app.core.security import verify_password
from app.core.sessions import issue_verified
from app.modules.access.adapters.delivery import Delivery
from app.modules.access.adapters.grants import SqlGrants
from app.modules.access.interface import recovery
from app.modules.access.ports.grants import DeliveryError
from app.modules.access.public import confirm_telegram

API = "/api/auth/"
INVITE = API + "invitations"
CONTACT = API + "contacts/"
RECOVER = API + "recovery/"
SESSIONS = API + "sessions"


def parallel(operation):
    gate = Barrier(2)

    def run(_):
        gate.wait(timeout=10)
        return operation()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return sorted(pool.map(run, range(2)))


@pytest.fixture()
def person(db, admin_client):
    name = secrets.token_hex(8)
    result = admin_client.post("/api/employees", json={"username": name, "full_name": "Проверка " + name})
    assert result.status_code == 200
    uid = db.scalar(select(User.id).where(User.username == name))
    return uid, {"employee_id": result.json()["id"]}


@pytest.fixture()
def delivery(monkeypatch):
    monkeypatch.setattr(settings, "security_origin", "https://example.org")
    messages = []
    monkeypatch.setattr(Delivery, "send_email", lambda _, address, link: messages.append((address, link)))
    monkeypatch.setattr(Delivery, "send_telegram", lambda _, chat, code: messages.append((chat, code)))
    return messages


def admin_code(monkeypatch):
    from app.modules.access.application import factors
    from tests.factor_helpers import next_code

    code = next_code("admin", monkeypatch)
    monkeypatch.setattr(recovery, "now", factors.clock)
    return code


def personal_invite(admin, target):
    result = admin.post(INVITE, json=target | {"personal": True, "identity_checked": True})
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    return {k: result.json()[k] for k in ("token", "code")}


def test_delivery_failure_and_audit_rollback(person, admin_client, monkeypatch, db, delivery):
    uid, target = person
    request = target | {"channel": "email", "email": "employee@example.org"}

    def failed(*args):
        raise DeliveryError()

    with monkeypatch.context() as scope:
        scope.setattr(Delivery, "send_email", failed)
        assert admin_client.post(CONTACT + "request", json=request).status_code == 400
    with monkeypatch.context() as scope:
        scope.setattr(SqlGrants, "audit", failed)
        assert admin_client.post(CONTACT + "request", json=request).status_code == 400
    assert db.get(SecurityContact, (uid, "email")) is None
    assert not db.scalar(select(SecurityGrant).where(SecurityGrant.user_id == uid))


def test_contacts_remote_activation(person, admin_client, manager_client, client, db, delivery, monkeypatch):
    uid, target = person
    from app.modules.access.application import factors

    email = secrets.token_hex(8) + "@example.org"
    payload = target | {"channel": "email", "email": email}
    assert manager_client.post(CONTACT + "request", json=payload).status_code == 403
    assert admin_client.post(INVITE, json=target | {"personal": False}).status_code == 409
    for version in (1, 2):
        result = admin_client.post(CONTACT + "request", json=payload)
        assert result.json() == {"version": version, "start": None}
    for index, status in ((0, 409), (1, 200), (1, 409)):
        address, link = delivery[index]
        assert address == email and link.startswith("https://example.org/#email=")
        assert client.post(CONTACT + "verify-email", json={"token": link.split("=")[1]}).status_code == status
    result = admin_client.post(CONTACT + "request", json=target | {"channel": "telegram"})
    token = result.json()["start"].split()[1]
    chat = secrets.randbelow(2**47) + 1
    assert not confirm_telegram(db, token, -chat, recovery.now())
    assert confirm_telegram(db, token, chat, recovery.now())
    db.commit()
    assert not confirm_telegram(db, token, chat, recovery.now())
    db.rollback()
    for channel, version in (("email", 2), ("telegram", 1)):
        review = admin_client.get(CONTACT + str(target["employee_id"]) + "/" + channel)
        assert review.json() == {"version": version, "value": email if channel == "email" else str(chat)}
        command = target | {
            "channel": channel,
            "version": version,
            "code": admin_code(monkeypatch),
            "identity_checked": True,
        }
        assert admin_client.post(CONTACT + "approve", json=command | {"version": version + 1}).status_code == 409
        assert admin_client.post(CONTACT + "approve", json=command).status_code == 200
    result = admin_client.post(INVITE, json=target | {"personal": False})
    assert result.status_code == 200 and result.json()["token"] is None and len(delivery) == 3
    token = delivery[-1][1].split("=")[1]
    for status in (200, 409):
        assert client.post(INVITE + "/send-code", json={"token": token}).status_code == status
    assert delivery[-1][0] == chat and len(delivery) == 4
    data = {"token": token, "code": delivery[-1][1], "password": "Az1!" + secrets.token_hex(12)}
    assert client.post(INVITE + "/activate", json=data).json() == {"enrollment": True}
    assert client.post(INVITE + "/activate", json=data).status_code == 409
    assert client.get(API + "me").status_code == 401
    setup = client.post(API + "factor/setup")
    assert setup.status_code == 200
    import pyotp

    code = pyotp.TOTP(setup.json()["manual_key"]).at(factors.clock())
    personal_invite(admin_client, target)
    assert client.post(API + "factor/confirm", json={"code": code}).status_code == 401
    assert db.get(User, uid).password_hash


def test_personal_revoke_expire_and_reissue(person, client, admin_client, monkeypatch, db):
    uid, target = person
    initial = datetime.now(UTC)
    monkeypatch.setattr(recovery, "now", lambda: initial)
    a = personal_invite(admin_client, target)
    assert client.post(INVITE + "/send-code", json={"token": a["token"]}).status_code == 409
    monkeypatch.setattr(recovery, "now", lambda: initial + timedelta(minutes=15))
    assert client.post(INVITE + "/activate", json=a).status_code == 409
    b = personal_invite(admin_client, target)
    assert admin_client.post(INVITE + "/revoke", json=target).status_code == 200
    assert client.post(INVITE + "/activate", json=b).status_code == 409
    c = personal_invite(admin_client, target)
    password = "Az1!" + secrets.token_hex(12)
    assert client.post(INVITE + "/activate", json=c | {"password": password}).status_code == 200
    d = personal_invite(admin_client, target)
    assert client.post(INVITE + "/activate", json=d | {"password": "overwrite"}).status_code == 409
    assert client.post(INVITE + "/activate", json=d).status_code == 200
    assert verify_password(password, db.get(User, uid).password_hash)


def start_activation(client, admin, target):
    invitation = personal_invite(admin, target)
    data = invitation | {"password": "Az1!" + secrets.token_hex(12)}
    assert client.post(INVITE + "/activate", json=data).status_code == 200


def activate(client, admin, target):
    import pyotp

    from app.modules.access.application import factors

    start_activation(client, admin, target)
    setup = client.post(API + "factor/setup")
    code = pyotp.TOTP(setup.json()["manual_key"]).at(factors.clock())
    assert client.post(API + "factor/confirm", json={"code": code}).status_code == 200


@pytest.mark.parametrize("purpose", ["password", "device", "both"])
@pytest.mark.parametrize("started", [False, True])
def test_recovery_requires_activation(person, admin_client, client, db, monkeypatch, purpose, started):
    uid, target = person
    if started:
        start_activation(client, admin_client, target)
    command = target | {
        "purpose": purpose, "identity_checked": True, "personal": True, "code": admin_code(monkeypatch),
    }
    reply = admin_client.post(RECOVER + "approve", json=command)
    assert reply.status_code == 409 and "приглашение" in reply.text
    assert not db.scalar(select(SecurityGrant).where(SecurityGrant.user_id == uid))
    personal_invite(admin_client, target)


def test_old_device_grant_cannot_replace_invitation(person, admin_client, client, db):
    uid, target = person
    token, _ = SqlGrants(db).create_grant(uid, "device", recovery.now() + timedelta(minutes=15), personal=True)
    db.commit()
    result = client.post(RECOVER + "complete", json={"token": token})
    assert result.status_code == 409 and "приглашение" in result.text
    assert client.post(API + "factor/setup").status_code != 200
    activate(client, admin_client, target)


def test_recovery_race(person, admin_client, client, db, monkeypatch, app_stack):
    uid, target = person
    activate(client, admin_client, target)
    user = db.get(User, uid)
    for name in ("unknown", user.username):
        result = client.post(RECOVER + "request", json={"username": name})
        assert result.status_code == 202 and result.json() == {"ok": True}
    payload = target | {
        "purpose": "password",
        "identity_checked": True,
        "personal": True,
        "code": admin_code(monkeypatch),
    }
    approval = admin_client.post(RECOVER + "approve", json=payload)
    assert approval.status_code == 200
    assert admin_client.post(RECOVER + "approve", json=payload).status_code == 401
    data = {"token": approval.json()["token"], "password": "Az1!" + secrets.token_hex(12)}

    def complete():
        return TestClient(app_stack["app"]).post(RECOVER + "complete", json=data).status_code

    assert parallel(complete) == [200, 409]
    db.expire_all()
    assert verify_password(data["password"], user.password_hash)
    assert not db.scalar(select(SecurityGrant).where(SecurityGrant.user_id == uid))


@pytest.mark.parametrize("purpose", ["device", "both"])
def test_recovery_device(person, client, admin_client, monkeypatch, purpose):
    _, target = person
    activate(client, admin_client, target)
    command = target | {
        "identity_checked": True,
        "personal": True,
        "purpose": purpose,
        "code": admin_code(monkeypatch),
    }
    result = admin_client.post(RECOVER + "approve", json=command)
    if purpose == "both":
        assert result.json() == {"repeat": True, "token": None, "code": None}
        result = admin_client.post(
            RECOVER + "approve",
            json=command | {"decision": "finish", "second_identity_checked": True, "code": admin_code(monkeypatch)},
        )
    token = result.json()["token"]
    data = {"token": token, "password": "Az1!" + secrets.token_hex(12)}
    assert (
        client.post(RECOVER + "complete", json=data if purpose == "device" else {"token": token}).status_code == 409
    )
    assert client.post(RECOVER + "complete", json=data if purpose == "both" else {"token": token}).json() == {
        "enrollment": True
    }
    assert client.post(API + "factor/setup").status_code == 200


def test_session_race(person, app_stack, client, admin_client, manager_client, db, monkeypatch):
    uid, _ = person
    url = API + "limits"
    assert manager_client.get(url).status_code == 403
    previous = admin_client.get(url).json()
    changed = previous | {"devices": 1, "idle_minutes": 5}
    try:
        assert admin_client.put(url, json=changed).json() == changed
        moment = datetime.now(UTC)

        def enter():
            with app_stack["SessionLocal"]() as connection:
                p = Principal(connection.get(User, uid), None)
                token = issue_verified(connection, p, moment, moment + timedelta(minutes=5))
                connection.commit()
                if isinstance(token, SessionLimitReached):
                    return "choice", token.token
                return "ok", token

        choice, issued = parallel(enter)
        assert (choice[0], issued[0]) == ("choice", "ok")
        client.cookies.set("session_choice", choice[1])
        assert client.post(SESSIONS + "/replace", json={"session_id": 99999999}).status_code == 409
        row = db.scalar(select(UserSession).where(UserSession.user_id == uid))
        assert client.post(SESSIONS + "/replace", json={"session_id": row.id}).status_code == 200
        assert client.get(SESSIONS).json()[0]["current"]
        assert client.delete(SESSIONS + "/99999999").status_code == 409
        assert client.post(SESSIONS + "/activity").status_code == 200
        assert client.post(SESSIONS + "/revoke-others").status_code == 200
        active = client.get(SESSIONS).json()[0]
        expired = datetime.fromisoformat(active["last_activity_at"]) + timedelta(minutes=5)
        with monkeypatch.context() as scope:
            scope.setattr("app.core.sessions.now", lambda: expired)
            assert client.get(API + "me").status_code == 401
        assert client.delete(SESSIONS + "/" + str(active["id"])).status_code == 200
        assert client.get(API + "me").status_code == 401
    finally:
        assert admin_client.put(url, json=previous).status_code == 200


def test_limit_audit_failure_leaves_no_grant(admin_client, db, client, monkeypatch):
    from app.modules.access.adapters.factors import SqlFactorStore
    from app.modules.access.application import factors
    from tests.conftest import ADMIN_PASSWORD
    from tests.factor_helpers import next_code

    url = API + "limits"
    previous = admin_client.get(url).json()
    uid = db.scalar(select(User.id).where(User.username == "admin"))
    try:
        assert admin_client.put(url, json=previous | {"devices": 1}).status_code == 200
        code = next_code("admin", monkeypatch)
        assert client.post(API + "login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
        token = client.cookies.get("factor_challenge")

        def unavailable(*args):
            raise DeliveryError()

        with monkeypatch.context() as scope:
            scope.setattr(SqlFactorStore, "audit", unavailable)
            with pytest.raises(DeliveryError):
                factors.verify(db, token, code)
        assert not db.scalar(
            select(SecurityGrant).where(SecurityGrant.user_id == uid, SecurityGrant.purpose == "replace")
        )
        result = client.post(API + "factor/verify", json={"code": code})
        assert result.json()["next"] == "choose_session"
        assert "session_choice" in client.cookies
        assert settings.cookie_name not in client.cookies
    finally:
        assert admin_client.put(url, json=previous).status_code == 200


def test_code_failure_rolls_back_outer_changes_and_counts_once(person, db, admin_client):
    from app.core.errors import Conflict
    from app.core.identity import FactorAttempt
    from app.modules.access.application.invitations import activate

    uid, target = person
    grant = personal_invite(admin_client, target)
    user = db.get(User, uid)
    before = user.role
    user.role = "supervisor"
    db.flush()
    wrong = "00000000" if grant["code"] != "00000000" else "11111111"
    now = datetime.now(UTC)
    with pytest.raises(Conflict):
        activate(db, grant["token"], wrong, None, now)
    db.expire_all()
    assert user.role == before
    assert list(
        db.scalars(select(FactorAttempt.ts).where(FactorAttempt.user_id == uid, FactorAttempt.purpose == "invite"))
    ) == [now]


def test_revoke_does_not_cancel_unrelated_factor_steps(person, admin_client, db):
    from app.core.identity import FactorChallenge

    uid, target = person
    moment = datetime.now(UTC)
    for purpose in ("setup", "change_password", "verify", "invite_setup"):
        db.add(
            FactorChallenge(
                user_id=uid,
                token_hash=secrets.token_hex(32),
                purpose=purpose,
                role="employee",
                expires_at=moment + timedelta(minutes=5),
            )
        )
    db.commit()
    assert admin_client.post(INVITE + "/revoke", json=target).status_code == 200
    assert set(db.scalars(select(FactorChallenge.purpose).where(FactorChallenge.user_id == uid))) == {
        "setup",
        "change_password",
        "verify",
    }


def test_revoke_refused_for_enrolled_employee(person, admin_client, db):
    from tests.factor_helpers import prepare

    uid, target = person
    prepare(db.get(User, uid).username)
    assert admin_client.post(INVITE, json=target | {"personal": True, "identity_checked": True}).status_code == 409
    assert admin_client.post(INVITE + "/revoke", json=target).status_code == 409


def test_admin_cannot_bypass_invite_denial(person, admin_client, monkeypatch):
    _, target = person
    monkeypatch.setattr("app.modules.access.adapters.grants.principal_permissions", lambda *_: set())
    assert admin_client.post(INVITE, json=target | {"personal": True, "identity_checked": True}).status_code == 403
    assert admin_client.post(INVITE + "/revoke", json=target).status_code == 403


def test_expired_session_not_reactivated_when_relaxing_limits(person, db, admin_client):
    from app.core.sessions import find_session, open_session

    uid, _ = person
    url = API + "limits"
    previous = admin_client.get(url).json()
    try:
        moment = datetime.now(UTC)
        token = open_session(db, db.get(User, uid), None, verified_at=moment)
        db.commit()
        row = find_session(db, token)
        row.last_activity_at = moment - timedelta(minutes=6)
        db.commit()
        assert admin_client.put(url, json=previous | {"idle_minutes": 5}).status_code == 200
        assert find_session(db, token) is None
        assert admin_client.put(url, json=previous | {"idle_minutes": None}).status_code == 200
        assert find_session(db, token) is None
    finally:
        assert admin_client.put(url, json=previous).status_code == 200


def test_untrusted_contact_and_mismatched_version(person, db, admin_client, client, monkeypatch, delivery):
    from app.core.errors import Conflict

    uid, target = person
    assert admin_client.post(CONTACT + "request", json=target | {"channel": "email"}).status_code == 422
    assert admin_client.post(INVITE, json=target | {"personal": True}).status_code == 422
    with monkeypatch.context() as scope:
        scope.setattr(settings, "security_origin", "http://example.org")
        assert (
            admin_client.post(
                CONTACT + "request", json=target | {"channel": "email", "email": "test@example.org"}
            ).status_code
            == 400
        )
    assert not delivery
    req = target | {"channel": "telegram"}
    response = admin_client.post(CONTACT + "request", json=req)
    token = response.json()["start"].split()[1]
    row = db.get(SecurityContact, (uid, "telegram"))
    row.version += 1
    db.commit()
    assert not confirm_telegram(db, token, 42, recovery.now())
    db.rollback()
    assert admin_client.post(INVITE, json=target | {"personal": False}).status_code == 409
    with pytest.raises(Conflict):
        SqlGrants(db).consume("unused", "invite", recovery.now())
    db.rollback()
    second = db.scalar(select(User).where(User.username == "admin"))
    db.add(SecurityContact(user_id=second.id, channel="telegram", value="123", version=1, verified_at=recovery.now()))
    db.commit()
    try:
        token = admin_client.post(CONTACT + "request", json=req).json()["start"].split()[1]
        assert not confirm_telegram(db, token, 123, recovery.now())
        db.rollback()
        assert not row.value and not row.verified_at
    finally:
        db.delete(db.get(SecurityContact, (second.id, "telegram")))
        db.commit()
    assert client.post(SESSIONS + "/replace", json={"session_id": 1}).status_code == 409


def test_session_invalidation_denials(person, db):
    from app.core.errors import Forbidden
    from app.modules.access.application import sessions

    uid, _ = person
    user = db.get(User, uid)
    moment = datetime.now(UTC)
    with pytest.raises(Forbidden):
        issue_verified(db, Principal(user, None), moment, moment)
    with pytest.raises(Forbidden):
        sessions.sessions(db, Principal(user, None, True), moment)
    with pytest.raises(Forbidden):
        sessions.modify(db, Principal(user, None), "activity", moment)
    user.is_active = False
    db.flush()
    with pytest.raises(Forbidden):
        SqlGrants(db).lock_actor(Principal(user, None))
    db.rollback()


def test_incorrect_invitation_codes(person, admin_client, client):
    _, target = person
    data = personal_invite(admin_client, target)
    data["code"] = "00000000" if data["code"] != "00000000" else "11111111"
    for status in (409, 409, 409, 409, 409, 429):
        assert client.post(INVITE + "/activate", json=data).status_code == status


def test_recovery_without_first_decision(person, admin_client, client, monkeypatch):
    _, target = person
    activate(client, admin_client, target)
    command = target | {
        "purpose": "both",
        "personal": True,
        "decision": "finish",
        "second_identity_checked": True,
        "code": admin_code(monkeypatch),
        "identity_checked": True,
    }
    assert admin_client.post(RECOVER + "approve", json=command).status_code == 409


def test_recovery_email_delivery(person, admin_client, client, db, monkeypatch, delivery):
    uid, target = person
    activate(client, admin_client, target)
    now = datetime.now(UTC)
    address = secrets.token_hex(8) + "@example.org"
    db.add(SecurityContact(user_id=uid, channel="email", value=address, version=1, verified_at=now, approved_at=now))
    db.commit()
    command = target | {
        "purpose": "password",
        "identity_checked": True,
        "personal": False,
        "code": admin_code(monkeypatch),
    }
    response = admin_client.post(RECOVER + "approve", json=command)
    assert response.status_code == 200 and response.json()["token"] is None
    assert (
        len(delivery) == 1
        and delivery[0][0] == address
        and delivery[0][1].startswith("https://example.org/#recover=")
    )


def test_idle_session_cannot_switch_identity_after_request_started(person, db, monkeypatch):
    from app.core.sessions import find_session, limits, open_session
    from app.modules.access.adapters.auth import SqlAuthStore

    uid, _ = person
    moment = datetime.now(UTC)
    user = db.get(User, uid)
    token = open_session(db, user, None, verified_at=moment)
    policy = limits(db)
    policy.idle_minutes = 5
    db.add(policy)
    db.flush()
    row = find_session(db, token)
    actor = Principal(user, None, session_id=row.id, factor_verified_at=moment)
    monkeypatch.setattr("app.modules.access.adapters.auth.now", lambda: row.last_activity_at + timedelta(minutes=5))
    try:
        assert not SqlAuthStore(db).consume_session(actor)
    finally:
        db.rollback()


def test_multiple_choices_after_lowering_device_limit(person, app_stack, admin_client, client, db, monkeypatch):
    from app.core.sessions import open_session

    uid, _ = person
    moment = datetime.now(UTC)
    deadline = moment + timedelta(minutes=2)
    user = db.get(User, uid)
    for _ in range(3):
        open_session(db, user, user.employee_id, verified_at=moment)
    db.commit()
    previous = admin_client.get(API + "limits").json()
    try:
        assert admin_client.put(API + "limits", json=previous | {"devices": 1}).status_code == 200
        choice = issue_verified(db, Principal(user, None), moment, deadline)
        db.commit()
        assert isinstance(choice, SessionLimitReached)
        old = choice.token
        ids = [s["id"] for s in choice.sessions]
        path = SESSIONS + "/replace"
        client.cookies.set("session_choice", old, domain="testserver.local")
        monkeypatch.setattr(recovery, "now", lambda: moment + timedelta(seconds=30))
        for i in range(2):
            result = client.post(path, json={"session_id": ids[i]})
            assert result.status_code == 200
            assert result.json()["next"] == "choose_session"
            assert [s["id"] for s in result.json()["sessions"]] == ids[i + 1 :]
            assert "Max-Age=90" in result.headers["set-cookie"]
            assert settings.cookie_name not in client.cookies
            assert client.get(API + "me").status_code == 401
            replay = TestClient(app_stack["app"])
            replay.cookies.set("session_choice", old)
            assert replay.post(path, json={"session_id": ids[i + 1]}).status_code == 409
            old = result.cookies.get("session_choice")
            db.expire_all()
            assert db.scalar(select(SecurityGrant.expires_at).where(SecurityGrant.user_id == uid)) == deadline
        with monkeypatch.context() as scope:
            scope.setattr(recovery, "now", lambda: deadline)
            assert client.post(path, json={"session_id": ids[-1]}).status_code == 409
        assert client.post(path, json={"session_id": ids[-1]}).json() == {"ok": True}
        assert "session_choice" not in client.cookies
        assert client.get(API + "me").status_code == 200
        assert len(client.get(SESSIONS).json()) == 1
    finally:
        assert admin_client.put(API + "limits", json=previous).status_code == 200
