"""Настройки доставки — операции прикладного слоя (ADR-0013, раздел 4): типизированные
отказы, отказ внешнего сервиса, запись аудита."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core import errors
from app.core.audit import AuditLog
from app.modules.notify.application import settings
from app.modules.notify.models import NotifyDispatch, NotifyTemplate
from app.modules.notify.ports.transports import TransportError


@pytest.fixture()
def admin(db):
    from app.core.auth import Principal
    from app.core.identity import User

    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _audits(db, action: str) -> int:
    db.rollback()
    return db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == action))


def test_transport_failure_is_upstream_error_without_audit(db, admin, monkeypatch):
    """Бот отказал: 502 с его текстом, в журнал аудита проверка не попадает."""
    def refuse(url, payload, files, timeout):
        raise TransportError("Telegram отклонил токен (401)")

    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", refuse)
    before = _audits(db, "notify_telegram_check")
    with pytest.raises(errors.UpstreamError, match="отклонил токен") as exc:
        settings.check_bot(db, admin, "1234567890:AAEtestTESTtestTESTtestTESTtestTEST")
    assert exc.value.status_code == 502
    assert _audits(db, "notify_telegram_check") == before


def test_successful_check_is_audited(db, admin, monkeypatch):
    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender",
                        lambda url, payload, files, timeout: {"ok": True, "result": {"id": 5, "username": "probe_bot"}})
    before = _audits(db, "notify_telegram_check")
    assert settings.check_bot(db, admin, "1234567890:AAEtestTESTtestTESTtestTESTtestTEST") == {
        "username": "probe_bot", "first_name": "", "id": 5}
    assert _audits(db, "notify_telegram_check") == before + 1


@pytest.mark.parametrize("call, error, text", [
    (lambda db, p: settings.send_test_email(db, p, "без собаки"), errors.Rejected, "корректный адрес"),
    (lambda db, p: settings.save_template_text(db, p, "нет", "x"), errors.NotFound, "Неизвестный раздел"),
    (lambda db, p: settings.save_template_text(db, p, "night", "{datte}"), errors.Rejected, "Неизвестные плейсхолдеры"),
    (lambda db, p: settings.preview_template("нет", ""), errors.NotFound, "Неизвестный раздел"),
    (lambda db, p: settings.resend(db, p, 10**9), errors.NotFound, "Запись журнала не найдена"),
])
def test_refusal_is_typed_error(db, admin, call, error, text):
    with pytest.raises(error, match=text):
        call(db, admin)


def test_resend_takes_failed_row_only_once(db, admin, monkeypatch):
    """Повтор берёт строку журнала в отправку до сети: отправленную повторно не отправит."""
    sent = []
    monkeypatch.setattr("app.modules.notify.application.dispatch.deliver",
                        lambda **kw: sent.append(kw["target"]) or "777")
    row = NotifyDispatch(domain="night", ref_id=1, channel="telegram", target="-100500", message="проба",
                         status="failed", attempts=1)
    db.add(row)
    db.commit()
    try:
        before = _audits(db, "notify_dispatch_resend")
        done = settings.resend(db, admin, row.id)
        assert (done["status"], done["attempts"], done["can_retry"]) == ("sent", 2, False)
        assert sent == ["-100500"] and _audits(db, "notify_dispatch_resend") == before + 1
        with pytest.raises(errors.Conflict, match="уже отправлена"):
            settings.resend(db, admin, row.id)
        assert sent == ["-100500"]
    finally:
        db.rollback()
        db.delete(db.get(NotifyDispatch, row.id))
        db.commit()


def test_preview_renders_sample_data():
    assert settings.preview_template("night", "Служба {service}, {time}") == "Служба Техническая служба, 02:48"
    assert settings.unknown_placeholders("night", "{date} {datte} {items}") == ["datte"]


def test_public_config_uses_callers_transaction(db):
    """После flush настройки видны в текущей сессии, откат возвращает прежнее значение."""
    from app.modules.notify import load_config, save_config

    before = load_config(db).timeout
    updated = 1 if before != 1 else 2
    try:
        assert save_config(db, {"notify_timeout": str(updated)}) == {"changed": ["notify_timeout"]}
        assert load_config(db).timeout == updated
    finally:
        db.rollback()
    assert load_config(db).timeout == before


def test_overview_only_reports_active_services_without_channels(db):
    from uuid import uuid4

    from app.modules.notify.interface.notify_api import overview_checks
    from app.modules.notify.models import ResponsibilityService

    prefix = uuid4().hex
    db.add_all([
        ResponsibilityService(name=prefix + "-late", sort_order=2),
        ResponsibilityService(name=prefix + "-early", sort_order=1),
        ResponsibilityService(name=prefix + "-off", active=False),
        ResponsibilityService(name=prefix + "-mail", use_email=True, email_to="demo@example.org"),
        ResponsibilityService(name=prefix + "-chat", use_telegram=True, chat_ids=[-1]),
    ])
    try:
        db.flush()
        warnings = [item["text"] for item in overview_checks(db) if prefix in item["text"]]
        assert len(warnings) == 2
        assert prefix + "-early" in warnings[0]
        assert prefix + "-late" in warnings[1]
    finally:
        db.rollback()


def test_journal_preserves_session_identity_and_order_on_equal_times(db):
    """Для повтора нужна та же запись, для выгрузки — стабильный порядок по времени и id."""
    from uuid import uuid4

    from app.core.time import local_now
    from app.modules.notify.application.dispatch import journal_of, notify_store

    domain = uuid4().hex
    ts = local_now()
    rows = [NotifyDispatch(domain=domain, ref_id=ref_id, ts=ts) for ref_id in (1, 2, 1)]
    db.add_all(rows)
    try:
        db.flush()
        first, second, last = rows
        assert notify_store(db).delivery(last.id) is last
        assert journal_of(db, domain) == [last, second, first]
        assert journal_of(db, domain, 1) == [last, first]
        assert journal_of(db, domain, limit=0) == [last]
    finally:
        db.rollback()


def test_public_chat_catalog_uses_callers_session(db):
    from uuid import uuid4

    from app.core.time import now
    from app.modules.notify.adapters.store import SqlNotifyStore
    from app.modules.notify.application import list_chats
    from app.modules.notify.domain.telegram import Group

    chat_id = -(uuid4().int % (2**52 - 1) + 1)

    try:
        store = SqlNotifyStore(db)
        store.record_group(1, Group(chat_id, "group", "Проверка каталога", "", 1, True), now())
        chats = list_chats(db=db)
        assert [row["title"] for row in chats if row["chat_id"] == chat_id] == ["Проверка каталога"]
    finally:
        db.rollback()
    assert all(row["chat_id"] != chat_id for row in list_chats(db))


def test_public_templates_use_callers_session(db):
    from uuid import uuid4

    from app.modules.notify.application import save_template, templates_payload

    def night_template():
        return next(row for row in templates_payload(db=db) if row["domain"] == "night")

    before = night_template()
    text = f"Проверка {uuid4().hex}"
    try:
        row = save_template(db=db, domain="night", text=text)
        assert isinstance(row, NotifyTemplate)
        assert row.domain == "night" and row.text == text
        assert night_template()["text"] == text
    finally:
        db.rollback()
    assert night_template() == before

def test_invalid_config_rolls_back_factor(db, admin, monkeypatch):
    from tests.factor_helpers import next_code

    code = next_code("admin", monkeypatch)
    with pytest.raises(errors.Rejected, match="none, starttls или ssl"):
        settings.save(db, admin, {"notify_smtp_security": "что-то"}, code=code)
    assert settings.save(db, admin, {}, code=code)["changed"] == []
