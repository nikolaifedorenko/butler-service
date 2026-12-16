"""Оставшиеся ветви модуля уведомлений: получатели, секреты, каталог чатов, шаблоны,
настройки транспорта и повтор доставки. Сеть не используется."""
from __future__ import annotations

import uuid

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import delete, select

from app.core.config import settings as app_settings
from app.modules.notify.adapters import secrets
from app.modules.notify.adapters.store import SqlNotifyStore
from app.modules.notify.application import chats, config, recipients, settings, templates
from app.modules.notify.application.secrets import encrypt_stored_secrets
from app.modules.notify.ports.transports import TransportError


@pytest.fixture()
def admin(db):
    from app.core.auth import Principal
    from app.core.identity import User

    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


# ── Получатели: причины «отправить нельзя» ──────────────────────────────────

def _service(db, **kw):
    from app.modules.notify.adapters.orm import ResponsibilityService

    svc = ResponsibilityService(name="Тестовая " + uuid.uuid4().hex[:8], **kw)
    db.add(svc)
    db.flush()
    return svc


def test_group_without_service_is_not_sendable(db):
    groups = recipients.group_by_service(SqlNotifyStore(db), [{"service_id": None, "sendable": True, "kind": "bad"}])
    assert len(groups) == 1
    group = groups[0]
    assert group["service_name"] == "Без службы" and group["ready"] is False
    assert group["problems"] == ["служба не задана — закрепите её за пунктом чек-листа"]


def test_group_problems_for_inactive_channelless_and_mailless_services(db):
    off = _service(db, active=False, use_telegram=True, chat_ids=[-1001])
    silent = _service(db, active=True, use_telegram=False, use_email=False)
    mailless = _service(db, active=True, use_email=True, email_to="")
    rows = [{"service_id": svc.id, "sendable": True, "kind": "bad"} for svc in (off, silent, mailless)]
    groups = {g["service_id"]: g for g in recipients.group_by_service(SqlNotifyStore(db), rows)}
    assert groups[off.id]["problems"] == ["служба отключена"]
    assert groups[silent.id]["problems"] == ["у службы не выбран канал доставки"]
    assert groups[mailless.id]["problems"] == ["не указан почтовый ящик службы"]
    assert all(not g["ready"] for g in groups.values())


# ── Секреты: ключи и перешифровка ────────────────────────────────────────────

def test_check_key_config_accepts_valid_key(monkeypatch):
    monkeypatch.setattr(app_settings, "notify_secret_key", Fernet.generate_key().decode())
    assert secrets.check_key_config() is None


def test_decrypt_without_key_marks_secret_unreadable(monkeypatch):
    monkeypatch.setattr(app_settings, "notify_secret_key", Fernet.generate_key().decode())
    stored = secrets.encrypt("токен")
    monkeypatch.setattr(app_settings, "notify_secret_key", "")
    assert secrets.decrypt(stored) == ("", False)


def test_encrypt_stored_secrets_without_key_and_nothing_plain(db, monkeypatch):
    monkeypatch.setattr(app_settings, "notify_secret_key", "")
    assert encrypt_stored_secrets(SqlNotifyStore(db), ("нет_такого_ключа",)) == 0


def test_encrypt_stored_secrets_skips_foreign_ciphertext(db, monkeypatch):
    from app.core.settings_store import Setting

    old, new, foreign = (Fernet.generate_key().decode() for _ in range(3))
    monkeypatch.setattr(app_settings, "notify_secret_key", old)
    mine = secrets.encrypt("мой секрет")
    monkeypatch.setattr(app_settings, "notify_secret_key", foreign)
    alien = secrets.encrypt("чужой секрет")
    monkeypatch.setattr(app_settings, "notify_secret_key", f"{new},{old}")
    keys = ("test_secret_mine", "test_secret_alien")
    db.add_all([Setting(key=keys[0], value=mine), Setting(key=keys[1], value=alien)])
    db.flush()
    try:
        assert encrypt_stored_secrets(SqlNotifyStore(db), keys) == 1        # свой перешифрован, чужой пропущен
        rotated = db.get(Setting, keys[0]).value
        assert secrets.decrypt(rotated) == ("мой секрет", True)
        assert db.get(Setting, keys[1]).value == alien
    finally:
        db.rollback()


# ── Каталог чатов: разбор обновлений ────────────────────────────────────────

def test_chats_from_updates_skips_malformed_and_untitled():
    updates = [
        "не словарь",
        {"message": {"chat": "не словарь"}},
        {"message": {"chat": {"title": "без id"}}},
        {"message": {"chat": {"id": 5, "type": "group"}}},          # без названия
        {"channel_post": {"chat": {"id": 5, "title": "Канал", "username": "chan"}}},
    ]
    assert chats.chats_from_updates(updates) == [
        {"chat_id": 5, "title": "Канал", "username": "chan", "kind": "group"}]


# ── Шаблоны: разделы и значения по умолчанию ────────────────────────────────

def test_domain_mappings_have_length():
    from app.core.manifest import notify_domains

    assert len(templates.DOMAIN_TITLES) == len(notify_domains()) > 0


def test_save_template_rejects_unknown_domain(db):
    with pytest.raises(ValueError, match="Неизвестный раздел"):
        templates.save_template(SqlNotifyStore(db), "нет-такого", "текст")


def test_save_template_default_text_is_not_stored(db):
    from app.modules.notify.adapters.orm import NotifyTemplate

    domain = next(iter(templates.DOMAIN_TITLES))
    # строку раздела мог оставить соседний тест этого воркера: убираем её в СВОЕЙ транзакции,
    # откат в конце вернёт чужую строку на место
    db.execute(delete(NotifyTemplate).where(NotifyTemplate.domain == domain))
    db.flush()
    try:
        row = templates.save_template(SqlNotifyStore(db), domain, templates.DEFAULT_TEMPLATES[domain])
        assert row.text == ""
        assert db.scalar(select(NotifyTemplate).where(NotifyTemplate.domain == domain)) is None
    finally:
        db.rollback()


def test_save_template_text_wraps_value_error(db, admin, monkeypatch):
    from app.core.errors import Rejected

    monkeypatch.setattr(settings, "save_template", lambda *a: (_ for _ in ()).throw(ValueError("сбой")))
    domain = next(iter(templates.DOMAIN_TITLES))
    with pytest.raises(Rejected, match="сбой"):
        settings.save_template_text(db, admin, domain, "текст")


# ── Настройки транспорта ─────────────────────────────────────────────────────

def test_save_config_skips_none_and_secrets_without_permission(db):
    out = config.save_config(SqlNotifyStore(db), {"notify_smtp_host": None, "notify_telegram_token": "секрет"},
                             allow_secrets=False)
    assert out == {"changed": []}


def test_int_setting_falls_back_on_garbage():
    assert config._int("мусор", 7, 1, 10) == 7
    assert config._int(None, 7, 1, 10) == 7
    assert config._int("3.9", 7, 1, 10) == 3
    assert config._int("99999", 7, 1, 10) == 10


# ── Повтор доставки ──────────────────────────────────────────────────────────

def _failed_row(db) -> int:
    from app.modules.notify.adapters.orm import NotifyDispatch

    row = NotifyDispatch(domain="t-resend", ref_id=1, channel="telegram", target="-1",
                         message="m", status="failed", attempts=1, error="сбой")
    db.add(row)
    db.commit()                      # claim() коммитит сам — строка должна быть видна другим сессиям
    return row.id


def _drop_row(db, row_id: int) -> None:
    from app.modules.notify.adapters.orm import NotifyDispatch

    db.rollback()
    db.execute(delete(NotifyDispatch).where(NotifyDispatch.id == row_id))
    db.commit()


def test_resend_transport_failure_is_upstream_error(db, admin, monkeypatch):
    from app.core.errors import UpstreamError

    rid = _failed_row(db)
    monkeypatch.setattr(settings, "deliver_row",
                        lambda *a, **kw: (_ for _ in ()).throw(TransportError("сеть пропала")))
    try:
        with pytest.raises(UpstreamError, match="сеть пропала"):
            settings.resend(db, admin, rid)
    finally:
        _drop_row(db, rid)


def test_resend_without_outcome_skips_trace(db, admin, monkeypatch):
    rid = _failed_row(db)
    monkeypatch.setattr(settings, "deliver_row", lambda *a, **kw: None)
    try:
        out = settings.resend(db, admin, rid)
        assert out["id"] == rid and out["channel"] == "telegram"
    finally:
        _drop_row(db, rid)
