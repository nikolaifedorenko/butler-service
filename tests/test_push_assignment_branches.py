"""Ветви доставки push-назначений (task_push/application/assignment.py): без настроек
толка — ничего; адрес или ключ подписки не прошёл проверку — предупреждение и выход."""
from __future__ import annotations

import logging
from types import SimpleNamespace

from app.modules.task_push.application import assignment as asn


def test_deliver_without_config_is_noop(monkeypatch):
    monkeypatch.setattr(asn, "push_config", lambda: None)
    assert asn.deliver_assignment(SimpleNamespace(), {"task_id": 1, "assignee_id": 2}, assignment_is_current=None) is None


def test_deliver_rejects_unsafe_address(db, monkeypatch, caplog):
    device = SimpleNamespace(user_id=1, role="employee", endpoint="https://push.example/x", p256dh="k", auth="a")
    store = SimpleNamespace(lock_recipient=lambda *_: device, permissions=lambda *_: {"tasks.view"})
    monkeypatch.setattr(asn, "push_config", lambda: SimpleNamespace(public_key="pub"))
    monkeypatch.setattr(asn, "send_push",
                        lambda *args, **kwargs: (_ for _ in ()).throw(asn.UnsafeAddress("нельзя")))
    def is_current(task_id, assignee_id, event_id):
        return True
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        asn.deliver_assignment(store, {"task_id": 1, "assignee_id": 2, "subscription_id": 3,
                                         "session_id": 4, "assignment_id": None},
                               assignment_is_current=is_current)
    assert any("не прошёл проверку" in record.message for record in caplog.records)
