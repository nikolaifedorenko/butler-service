from __future__ import annotations

import base64

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr

from app.core.config import settings
from app.modules.jobs.adapters.queue import SqlQueueStore
from app.modules.task_push.adapters.store import SqlPushStore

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
def push_enabled(monkeypatch):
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
    assert enqueue_assignment(SqlPushStore(db), SqlQueueStore(db), 305, assignee_id, assignment_id=12) == 1
    query = select(Job).where(Job.name == ASSIGNMENT_JOB)
    with app_stack["SessionLocal"]() as witness:
        assert witness.scalar(query) is None
    db.rollback()
    assert db.scalar(query) is None

    assert enqueue_assignment(SqlPushStore(db), SqlQueueStore(db), 305, assignee_id, assignment_id=12) == 1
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
    assignment.enqueue_assignment(SqlPushStore(db), SqlQueueStore(db), 305, assignee_id, assignment_id=12)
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

    monkeypatch.setattr("app.modules.task_push.adapters.webpush.send_push", should_not_send)

    def current(task_id, employee_id, assignment_id):
        assert (task_id, employee_id, assignment_id) == (305, assignee_id, 12)
        return change != "task"

    try:
        assignment.deliver_assignment(SqlPushStore(db), job.payload, assignment_is_current=current)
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

    from sqlalchemy import select

    from app.modules.jobs.adapters.queue import SqlWorkerSessions
    from app.modules.jobs.application import runner
    from app.modules.task_push.adapters.orm import PushSubscription
    from app.modules.task_push.application import assignment

    assignee_id, payload = push_device
    assignment.enqueue_assignment(SqlPushStore(db), SqlQueueStore(db), 309, assignee_id)
    db.commit()
    calls = []

    def send(endpoint, p256dh, auth, config, task_id):
        calls.append(task_id)
        assert endpoint == payload["endpoint"]
        return status_code

    monkeypatch.setattr("app.modules.task_push.adapters.webpush.send_push", send)
    def worker(session, data):
        assignment.deliver_assignment(SqlPushStore(session), data, assignment_is_current=lambda *_: True)

    result = runner.run_pending(SqlWorkerSessions(app_stack["SessionLocal"]), {assignment.ASSIGNMENT_JOB: worker})
    assert result.retried == retried
    assert result.done == 1 - retried
    assert calls == [309]
    assert (db.scalar(select(PushSubscription).where(PushSubscription.endpoint == payload["endpoint"])) is not None) == live


def test_push_body_is_encrypted_and_contains_only_task_id(push_enabled, monkeypatch):
    import json

    import http_ece

    from app.modules.task_push.adapters import webpush
    from app.modules.task_push.adapters.config import push_config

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
    from app.modules.task_push.adapters.validation import push_endpoint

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
        assert employee_client.get(CONFIG).json() == {"enabled": False, "public_key": None}
        assert employee_client.put(SUBSCRIPTION, json=payload).status_code == 403
    finally:
        db.delete(denied)
        if allowed.id is not None:
            db.delete(allowed)
        db.commit()


def test_real_tasks_enqueue_only_current_assignment_delivery(
    db, admin_client, manager_client, push_device, monkeypatch, caplog,
):
    from importlib import import_module
    from json import loads

    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.core.manifest import registered
    from app.modules.jobs.adapters.orm import Job
    from app.modules.jobs.adapters.queue import SqlWorkerSessions
    from app.modules.jobs.application.runner import run_pending
    from app.modules.task_push.application import assignment

    first_employee, _ = push_device
    second_employee = manager_client.get("/api/auth/me").json()["user"]["employee_id"]
    second_device = subscription("second-assignee")
    assert manager_client.put(SUBSCRIPTION, json=second_device).status_code == 204

    tasks = "/api/tasks"
    created = admin_client.post(tasks, headers={"X-Request-ID": "trace-created-task"}, json={
        "title": "Проверить готовность",
        "assignee_id": first_employee,
        "due_at": "2099-01-01T12:00:00",
    })
    assert created.status_code == 200
    task = created.json()
    url = f'{tasks}/{task["id"]}'
    assert admin_client.post(f"{url}/comments", json={"text": "Уточнить детали"}).status_code == 200
    changed = admin_client.patch(url, json={"status": "in_progress", "revision": task["revision"]}).json()
    reassigned = admin_client.patch(url, json={
        "assignee_id": second_employee, "revision": changed["revision"],
    }).json()
    reassigned_back = admin_client.patch(url, json={
        "assignee_id": first_employee, "revision": reassigned["revision"],
    }).json()
    assert admin_client.patch(url, json={
        "assignee_id": first_employee, "revision": reassigned_back["revision"],
    }).status_code == 200

    jobs = list(db.scalars(select(Job).where(Job.name == assignment.ASSIGNMENT_JOB).order_by(Job.id)))
    assert [job.payload["assignee_id"] for job in jobs] == [first_employee, second_employee, first_employee]
    assert [entry["id"] for entry in reassigned_back["history"] if entry["kind"] in ("created", "assigned")] == [
        job.payload["assignment_id"] for job in jobs
    ]
    assert getattr(jobs[0], "request_id", None) == created.headers["X-Request-ID"]

    sent = []
    monkeypatch.setattr("app.modules.task_push.adapters.webpush.send_push", lambda endpoint, *args: sent.append(endpoint) or 201)
    spec = next(spec for module in registered() for spec in module.jobs if spec.name == assignment.ASSIGNMENT_JOB)
    path, name = spec.handler.split(":")
    handler = getattr(import_module(path), name)
    caplog.set_level("INFO", logger="uvicorn.error")
    run_pending(SqlWorkerSessions(SessionLocal), {assignment.ASSIGNMENT_JOB: handler}, limit=len(jobs))
    assert sent == [push_device[1]["endpoint"]]
    events = [loads(entry.message) for entry in caplog.records if entry.message.startswith("{")]
    tracked = [event for event in events if event.get("job_id") == jobs[0].id]
    expected = [
        ("job_claimed", 1, "running"),
        ("job_finished", 1, "done"),
    ]
    assert [(event["event"], event["attempt"], event["status"]) for event in tracked] == expected
    assert {event["request_id"] for event in tracked} == {"trace-created-task"}
    assert {event["subject_id"] for event in tracked} == {task["id"]}
    assert all("payload" not in event for event in tracked)


def test_push_tries_other_vetted_addresses_before_sending(monkeypatch):
    import ipaddress

    from app.modules.task_push.adapters import webpush
    from app.modules.task_push.adapters.validation import push_endpoint

    addresses = [ipaddress.ip_address("2001:4860:4860::8888"), ipaddress.ip_address("8.8.8.8")]
    attempts, sent = [], []

    class Connection:
        def __init__(self, host, address):
            assert host == "fcm.googleapis.com"
            self.address = address
            self.connected = False

        def connect(self):
            attempts.append(self.address)
            if self.address == addresses[0]:
                raise TimeoutError()
            self.connected = True

        def request(self, method, path, *, body, headers):
            if not self.connected:
                self.connect()
            sent.append((self.address, method, path, body))

        def getresponse(self):
            from contextlib import nullcontext
            from types import SimpleNamespace

            return nullcontext(SimpleNamespace(status=201))

        def close(self):
            self.connected = False

    monkeypatch.setattr(webpush, "_public_addresses", lambda _: addresses)
    monkeypatch.setattr(webpush, "_PinnedHTTPSConnection", Connection)
    endpoint = push_endpoint(subscription("multiple-addresses")["endpoint"])
    assert webpush._post(endpoint, {}, b"encrypted") == 201
    assert attempts == addresses
    assert sent == [(addresses[1], "POST", "/fcm/send/multiple-addresses", b"encrypted")]

def test_assignment_and_push_rollback_after_enqueue(admin_client, manager_client, db, push_device, monkeypatch):
    """После flush задания сбой откатывает также смену исполнителя и новую запись истории."""
    from sqlalchemy import select

    from app.modules.jobs.adapters.orm import Job
    from app.modules.tasks.adapters.orm import Task, TaskEvent

    target, _ = push_device
    original = manager_client.get("/api/auth/me").json()["user"]["employee_id"]
    response = admin_client.post("/api/tasks", json={
        "title": "Проверка отката назначения", "assignee_id": original, "due_at": "2099-01-01T12:00:00",
    })
    assert response.status_code == 200
    task = response.json()
    task_id = task["id"]
    add = SqlQueueStore.add

    def unexpected_transaction(store):
        pytest.fail("При назначении очередь не должна открывать собственную транзакцию")

    monkeypatch.setattr(SqlQueueStore, "transaction", unexpected_transaction)

    def fail_after_enqueue(store, job):
        job_id = add(store, job)
        assert store.db.get(Job, job_id).subject_id == task_id
        assert store.db.get(Task, task_id).assignee_id == target
        assert store.db.get(TaskEvent, job.payload["assignment_id"]).kind == "assigned"
        raise RuntimeError("Отказ после постановки")

    monkeypatch.setattr(SqlQueueStore, "add", fail_after_enqueue)
    with pytest.raises(RuntimeError, match="Отказ после постановки"):
        admin_client.patch(f"/api/tasks/{task_id}", json={"assignee_id": target, "revision": task["revision"]})

    saved = db.get(Task, task_id)
    assert (saved.assignee_id, saved.revision) == (original, task["revision"])
    assert list(db.scalars(select(TaskEvent.id).where(TaskEvent.task_id == task_id))) == [task["history"][0]["id"]]
    assert db.scalar(select(Job.id).where(Job.subject_id == task_id)) is None
