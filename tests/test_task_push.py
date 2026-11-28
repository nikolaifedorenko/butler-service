from __future__ import annotations

import base64

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr

from app.core.config import settings

CONFIG = "/api/task-push/config"
SUBSCRIPTION = "/api/task-push/subscription"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def subscription(label: str, **changes) -> dict:
    key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{label}",
        "keys": {"p256dh": b64(key), "auth": b64(b"a" * 16)},
        **changes,
    }


@pytest.fixture
def push_enabled(monkeypatch, app_stack):
    from app.core import permissions

    # На отдельной ветке подписок каталог ещё не включает манифест «Задач».
    if "tasks.view" not in permissions.ALL_KEYS:
        monkeypatch.setattr(permissions, "ALL_KEYS", [*permissions.ALL_KEYS, "tasks.view", "tasks.assign"])
        for role in ["employee", "manager", "supervisor"]:
            monkeypatch.setitem(permissions.ROLE_DEFAULTS, role, permissions.ROLE_DEFAULTS[role] | {"tasks.view"})
    monkeypatch.setitem(settings.__dict__, "task_push_vapid_private_key", SecretStr(b64(b"\x01" * 32)))
    monkeypatch.setitem(settings.__dict__, "task_push_vapid_subject", "mailto:push@example.org")


def test_disabled_config_stays_available_without_private_key(employee_client):
    assert employee_client.get(CONFIG).json() == {"enabled": False, "public_key": None}
    assert employee_client.put(SUBSCRIPTION, json=subscription("disabled")).status_code == 503


def test_config_is_authenticated_and_exposes_only_public_key(client, employee_client, push_enabled):
    assert client.get(CONFIG).status_code == 401
    config = employee_client.get(CONFIG).json()
    expected = ec.derive_private_key(int.from_bytes(b"\x01" * 32), ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    assert config == {"enabled": True, "public_key": b64(expected)}


def test_endpoint_belongs_to_current_account(employee_client, manager_client, push_enabled):
    payload = subscription("account-owner")
    endpoint = {"endpoint": payload["endpoint"]}
    assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 204
    assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 204
    assert manager_client.put(SUBSCRIPTION, json=payload).status_code == 409
    assert manager_client.request("DELETE", SUBSCRIPTION, json=endpoint).status_code == 204
    assert manager_client.put(SUBSCRIPTION, json=payload).status_code == 409
    assert employee_client.request("DELETE", SUBSCRIPTION, json=endpoint).status_code == 204
    assert manager_client.put(SUBSCRIPTION, json=payload).status_code == 204


@pytest.mark.parametrize("endpoint", [
    "http://fcm.googleapis.com/fcm/send/token",
    "https://example.org/fcm/send/token",
    "https://fcm.googleapis.com:8443/fcm/send/token",
    "https://fcm.googleapis.com/other-service",
    "https://fcm.googleapis.com/fcm/send/alias?",
    "https://web.push.apple.com/..",
])
def test_subscription_rejects_untrusted_urls(employee_client, push_enabled, endpoint):
    assert employee_client.put(SUBSCRIPTION, json=subscription("invalid", endpoint=endpoint)).status_code == 422


def test_subscription_rejects_invalid_curve_point(employee_client, push_enabled):
    payload = subscription("invalid-key")
    payload["keys"]["p256dh"] = b64(b"\x04" + b"\x00" * 64)
    assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 422


def test_impersonation_cannot_change_subscriptions(manager_client, employee_client, push_enabled):
    employee_id = employee_client.get("/api/auth/me").json()["user"]["employee_id"]
    assert manager_client.post("/api/auth/impersonate", json={"employee_id": employee_id}).status_code == 200
    assert manager_client.get(CONFIG).json() == {"enabled": False, "public_key": None}
    payload = subscription("impersonation")
    assert manager_client.put(SUBSCRIPTION, json=payload).status_code == 403
    assert manager_client.request("DELETE", SUBSCRIPTION, json={"endpoint": payload["endpoint"]}).status_code == 403


def test_sign_out_releases_device_authorization(employee_client, manager_client, push_enabled):
    payload = subscription("signed-out")
    assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 204
    assert employee_client.post("/api/auth/logout").status_code == 200
    assert manager_client.put(SUBSCRIPTION, json=payload).status_code == 204


@pytest.fixture
def push_device(employee_client, db, push_enabled):
    from sqlalchemy import delete

    from app.modules.jobs.adapters.orm import Job
    from app.modules.task_push.adapters.orm import PushSubscription
    from app.modules.task_push.application.assignment import ASSIGNMENT_JOB

    db.execute(delete(PushSubscription))
    db.execute(delete(Job).where(Job.name == ASSIGNMENT_JOB))
    db.commit()
    payload = subscription("worker-test")
    assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 204
    return employee_client.get("/api/auth/me").json()["user"]["employee_id"], payload


def test_assignment_enqueue_rolls_back_with_assigner(db, app_stack, push_device):
    from sqlalchemy import select

    from app.modules.jobs.adapters.orm import Job
    from app.modules.task_push.application.assignment import ASSIGNMENT_JOB, enqueue_assignment

    assignee_id, _ = push_device
    assert enqueue_assignment(db, 305, assignee_id, assignment_id=12) == 1
    query = select(Job).where(Job.name == ASSIGNMENT_JOB)
    with app_stack["SessionLocal"]() as witness:
        assert witness.scalar(query) is None
    db.rollback()
    assert db.scalar(query) is None

    assert enqueue_assignment(db, 305, assignee_id, assignment_id=12) == 1
    db.commit()
    with app_stack["SessionLocal"]() as witness:
        job = witness.scalar(query)
        assert job.payload["task_id"] == 305
        assert job.payload["assignee_id"] == assignee_id
        assert job.payload["assignment_id"] == 12
        assert set(job.payload) == {"task_id", "assignee_id", "assignment_id", "subscription_id", "session_id"}


@pytest.mark.parametrize("change", ["task", "session", "device", "account", "permission"])
def test_worker_rechecks_authorization_before_delivery(employee_client, db, push_device, monkeypatch, change):
    from sqlalchemy import select, update

    from app.core.identity import AccessGrant, User, UserSession
    from app.core.time import now
    from app.modules.jobs.adapters.orm import Job
    from app.modules.task_push.application import assignment

    assignee_id, payload = push_device
    assignment.enqueue_assignment(db, 305, assignee_id, assignment_id=12)
    db.commit()
    job = db.scalar(select(Job).where(Job.name == assignment.ASSIGNMENT_JOB))
    user_id = employee_client.get("/api/auth/me").json()["user"]["id"]
    if change == "session":
        db.execute(update(UserSession).where(UserSession.id == job.payload["session_id"]).values(expires_at=now()))
    if change == "device":
        assert employee_client.request("DELETE", SUBSCRIPTION, json={"endpoint": payload["endpoint"]}).status_code == 204
        assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 204
    if change == "account":
        db.execute(update(User).where(User.id == user_id).values(is_active=False))
    grant = None
    if change == "permission":
        grant = AccessGrant(user_id=user_id, permission="tasks.view", effect="deny")
        db.add(grant)
    db.commit()

    def should_not_send(*args):
        pytest.fail("unauthorized notification was sent")

    monkeypatch.setattr(assignment, "send_push", should_not_send)

    def current(session, task_id, employee_id, assignment_id):
        assert (task_id, employee_id, assignment_id) == (305, assignee_id, 12)
        return change != "task"

    try:
        assignment.deliver_assignment(db, job.payload, assignment_is_current=current)
    finally:
        if change == "account":
            db.execute(update(User).where(User.id == user_id).values(is_active=True))
        if grant is not None:
            db.delete(grant)
        db.commit()


@pytest.mark.parametrize(("status_code", "retried", "live"), [
    (201, 0, True), (410, 0, False), (404, 0, False), (307, 0, True), (429, 1, True), (503, 1, True),
])
def test_worker_retries_only_transient_delivery_errors(db, app_stack, push_device, monkeypatch,
                                                       status_code, retried, live):
    from functools import partial

    from sqlalchemy import select

    from app.modules.jobs.application import runner
    from app.modules.task_push.adapters.orm import PushSubscription
    from app.modules.task_push.application import assignment

    assignee_id, payload = push_device
    assignment.enqueue_assignment(db, 309, assignee_id)
    db.commit()
    calls = []

    def send(endpoint, p256dh, auth, config, task_id):
        calls.append(task_id)
        assert endpoint == payload["endpoint"]
        return status_code

    monkeypatch.setattr(assignment, "send_push", send)
    worker = partial(assignment.deliver_assignment, assignment_is_current=lambda *_: True)
    result = runner.run_pending(app_stack["SessionLocal"], {assignment.ASSIGNMENT_JOB: worker})
    assert result.retried == retried
    assert result.done == 1 - retried
    assert calls == [309]
    assert (db.scalar(select(PushSubscription).where(PushSubscription.endpoint == payload["endpoint"])) is not None) == live


def test_push_body_is_encrypted_and_contains_only_task_id(push_enabled, monkeypatch):
    import json

    import http_ece

    from app.modules.task_push.adapters import webpush
    from app.modules.task_push.application.config import push_config

    private_key = ec.generate_private_key(ec.SECP256R1())
    browser_public = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = b"b" * 16
    body = None
    config = push_config()
    assert config is not None

    def post(endpoint, headers, data):
        nonlocal body
        assert endpoint.hostname == "fcm.googleapis.com"
        assert headers["Content-Encoding"] == "aes128gcm"
        assert headers["Authorization"].startswith("vapid t=")
        assert headers["Authorization"].endswith(f",k={config.public_key}")
        body = data
        return 201

    monkeypatch.setattr(webpush, "_post", post)
    assert webpush.send_push(subscription("encrypted")["endpoint"], b64(browser_public), b64(auth), config, 41) == 201
    assert body is not None
    assert json.loads(http_ece.decrypt(body, private_key=private_key, auth_secret=auth, version="aes128gcm")) == {
        "task_id": 41
    }


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.2.3", "::1", "ff05::a", "::ffff:10.1.2.3"])
def test_delivery_rejects_non_public_dns_results(monkeypatch, address):
    import socket

    from app.modules.task_push.adapters import webpush

    ipv6 = ":" in address
    sockaddr = (address, 443, 0, 0) if ipv6 else (address, 443)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET6 if ipv6 else socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr),
    ])
    with pytest.raises(webpush.UnsafeAddress):
        webpush._public_addresses("fcm.googleapis.com")


def test_delivery_uses_pinned_address_and_does_not_follow_redirect(monkeypatch):
    import io
    import socket
    import ssl

    from app.modules.task_push.adapters import webpush
    from app.modules.task_push.domain.validation import push_endpoint

    lookups = []
    connections = []
    tls_hosts = []
    wire = []

    def lookup(host, port, **options):
        lookups.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", port))]

    class Socket:
        def settimeout(self, timeout):
            assert timeout > 0

        def connect(self, address):
            connections.append(address)

        def sendall(self, data):
            wire.append(data)

        def makefile(self, mode):
            return io.BytesIO(b"HTTP/1.1 307 Redirect\r\nLocation: https://example.org/\r\nContent-Length: 0\r\n\r\n")

        def close(self):
            pass

    class TLS:
        def wrap_socket(self, connected, server_hostname):
            tls_hosts.append(server_hostname)
            return connected

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket, "socket", lambda *_: Socket())
    monkeypatch.setattr(ssl, "create_default_context", lambda *args, **kwargs: TLS())
    endpoint = push_endpoint(subscription("redirect")["endpoint"])
    assert webpush._post(endpoint, {}, b"encrypted") == 307
    assert lookups == ["fcm.googleapis.com."]
    assert connections == [("93.184.216.34", 443)]
    assert tls_hosts == ["fcm.googleapis.com"]
    assert b"Host: fcm.googleapis.com\r\n" in b"".join(wire)



def test_task_permission_controls_registration_but_not_revocation(employee_client, db, push_enabled):
    from app.core.identity import AccessGrant

    payload = subscription("permission-change")
    assert employee_client.get(CONFIG).json()["enabled"] is True
    assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 204
    user_id = employee_client.get("/api/auth/me").json()["user"]["id"]
    denied = AccessGrant(user_id=user_id, permission="tasks.view", effect="deny")
    allowed = AccessGrant(user_id=user_id, permission="tasks.assign", effect="allow")
    db.add(denied)
    db.commit()
    try:
        assert employee_client.get(CONFIG).json() == {"enabled": False, "public_key": None}
        assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 403
        assert employee_client.request("DELETE", SUBSCRIPTION, json={"endpoint": payload["endpoint"]}).status_code == 204
        db.add(allowed)
        db.commit()
        assert employee_client.get(CONFIG).json()["enabled"] is True
        assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 204
    finally:
        db.delete(denied)
        if allowed.id is not None:
            db.delete(allowed)
        db.commit()
