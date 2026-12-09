"""Ветви доставки push-назначений (task_push/application/assignment.py): без настроек
толка — ничего; адрес или ключ подписки не прошёл проверку — предупреждение и выход."""
from __future__ import annotations

import logging
from types import SimpleNamespace

from app.modules.task_push.application import assignment as asn


def test_deliver_without_config_is_noop(db, monkeypatch):
    monkeypatch.setattr(asn, "push_config", lambda: None)
    assert asn.deliver_assignment(db, {"task_id": 1, "assignee_id": 2}, assignment_is_current=None) is None


def test_deliver_rejects_unsafe_address(db, monkeypatch, caplog):
    class _Chain:                                   # SELECT-цепочка: add_columns/where/with_for_update
        def add_columns(self, *args):
            return self

        def where(self, *args):
            return self

        def with_for_update(self, **kwargs):
            return self

    device = SimpleNamespace(user_id=1, endpoint="https://push.example/x", p256dh="k", auth="a")
    fake_db = SimpleNamespace(
        execute=lambda *args, **kwargs: SimpleNamespace(one_or_none=lambda: (device, "employee")),
        delete=lambda row: None,
    )
    monkeypatch.setattr(asn, "_active_devices", lambda *args, **kwargs: _Chain())
    monkeypatch.setattr(asn, "push_config", lambda: SimpleNamespace(public_key="pub"))
    monkeypatch.setattr(asn, "has_task_access", lambda db, uid, role: True)
    monkeypatch.setattr(asn, "send_push",
                        lambda *args, **kwargs: (_ for _ in ()).throw(asn.UnsafeAddress("нельзя")))
    def is_current(db, task_id, assignee_id, event_id):
        return True
    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        asn.deliver_assignment(fake_db, {"task_id": 1, "assignee_id": 2, "subscription_id": 3,
                                         "session_id": 4, "assignment_id": None},
                               assignment_is_current=is_current)
    assert any("не прошёл проверку" in record.message for record in caplog.records)
