"""Контракт очереди заданий. Транспорт заменён локальным получателем."""
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.modules.task_push.application import assignment
from app.modules.task_push.ports.delivery import PushClient, TransientPushError
from app.modules.task_push.ports.store import Device, Recipient
from app.modules.tasks.application.notifications import TaskResources
from app.modules.tasks.interface import worker

SAVED = {"task_id": 1, "assignee_id": 2, "assignment_id": 3, "subscription_id": 4, "session_id": 5}


@pytest.fixture
def resources(monkeypatch):
    recipient = Recipient(6, "employee", "endpoint", "key", "auth")
    push = SimpleNamespace(devices=lambda *_: [Device(4, 5)], lock_recipient=lambda *_: recipient,
                           permissions=lambda *_: {"tasks.view"}, sent=[], deleted=[], status=201,
                           queued=[])

    def send(*args):
        push.sent.append(args)
        return push.status

    push.delete_locked = lambda: push.deleted.append(4)
    monkeypatch.setattr(assignment, "push_config", lambda: PushClient("public", send))
    monkeypatch.setattr(worker.providers, "resources", lambda session: session, raising=False)
    return TaskResources(SimpleNamespace(is_current=lambda *args: args == (1, 2, 3)),
                         push, SimpleNamespace(add=push.queued.append))


@pytest.mark.parametrize("invalid", [{"task_id": True}, {"session_id": "5"}, {"assignee_id": 0},
                                     {"assignment_id": -1}, {"subscription_id": None}, {"endpoint": "other"}])
def test_invalid_payload_rejected_before_lookup(resources, invalid):
    resources.push.lock_recipient = lambda *_: pytest.fail("unexpected lookup")
    with pytest.raises(ValidationError):
        worker.deliver_task_assignment(resources, SAVED | invalid)


def test_enqueue_checks_ids_before_writing_in_caller_transaction(resources):
    with pytest.raises(ValidationError):
        assignment.enqueue_assignment(resources.push, resources.jobs, 1, 2, assignment_id=0)
    assert not resources.push.queued
    assert assignment.enqueue_assignment(resources.push, resources.jobs, 1, 2, assignment_id=3) == 1
    job, = resources.push.queued
    assert (job.name, job.subject_id, job.payload) == ("task_assignment_push", 1, SAVED)
    worker.deliver_task_assignment(resources, job.payload)
    assert resources.push.sent == [("endpoint", "key", "auth", 1)]


def test_disabled_and_stale_assignments(resources, monkeypatch):
    for event in (None, 7):
        worker.deliver_task_assignment(resources, SAVED | {"assignment_id": event})
    resources.push.permissions = lambda *_: set()
    worker.deliver_task_assignment(resources, SAVED)
    resources.push.lock_recipient = lambda *_: None
    worker.deliver_task_assignment(resources, SAVED)
    monkeypatch.setattr(assignment, "push_config", lambda: None)
    assert assignment.enqueue_assignment(resources.push, resources.jobs, 1, 2) == 0
    worker.deliver_task_assignment(resources, SAVED)
    assert not resources.push.sent


@pytest.mark.parametrize("status", [408, 429, 500])
def test_retry(resources, status):
    resources.push.status = status
    with pytest.raises(TransientPushError):
        worker.deliver_task_assignment(resources, SAVED)
    assert not resources.push.deleted


@pytest.mark.parametrize("status", [404, 410, 403])
def test_permanent_failure(resources, status):
    resources.push.status = status
    worker.deliver_task_assignment(resources, SAVED)
    assert resources.push.deleted == ([] if status == 403 else [4])


def test_invalid_key(resources, monkeypatch):
    def reject(*args):
        raise ValueError

    monkeypatch.setattr(assignment, "push_config", lambda: PushClient("public", reject))
    worker.deliver_task_assignment(resources, SAVED)
    assert not resources.push.deleted


@pytest.mark.parametrize("field", SAVED)
def test_missing_field_rejected(resources, field):
    data = SAVED.copy()
    del data[field]
    with pytest.raises(ValidationError):
        worker.deliver_task_assignment(resources, data)
    assert not resources.push.sent
