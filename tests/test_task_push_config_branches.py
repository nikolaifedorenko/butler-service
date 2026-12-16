"""Ветви конфигурации Web Push (task_push/adapters/config.py): битый ключ VAPID —
конфигурации нет."""
from __future__ import annotations

from app.modules.task_push.adapters import config


def test_push_config_with_bad_key_is_none(monkeypatch):
    monkeypatch.setattr(config.settings, "task_push_vapid_private_key",
                        type("Secret", (), {"get_secret_value": lambda self: "битый-ключ"})())
    monkeypatch.setattr(config.settings, "task_push_vapid_subject", "mailto:push@butler.service")
    assert config.push_config() is None
