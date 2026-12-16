"""Ветви транспортов доставки и края outbox: сбои подключения и авторизации SMTP,
разбор ответов Telegram, вложения. Сеть и SMTP подменяются — прогон не выходит наружу."""
from __future__ import annotations

import smtplib
from email.message import EmailMessage

import pytest

from app.modules.notify.adapters.transports import email as email_transport
from app.modules.notify.adapters.transports import telegram as telegram_transport
from app.modules.notify.application.config import NotifyConfig
from app.modules.notify.ports.transports import TransportError, UnknownDelivery

CFG = NotifyConfig(telegram_token="t", smtp_host="smtp.example", email_from="app@example.com")


class _FakeSMTP:
    """Заглушка smtplib: записывает вызовы, ошибки задаёт тест."""

    instances: list[_FakeSMTP] = []
    connect_error: Exception | None = None
    starttls_error: Exception | None = None
    login_error: Exception | None = None
    send_error: Exception | None = None

    def __init__(self, host, port, timeout=None):
        if type(self).connect_error is not None:
            raise type(self).connect_error
        self.host, self.port = host, port
        self.calls: list[str] = []
        type(self).instances.append(self)

    def starttls(self):
        self.calls.append("starttls")
        if type(self).starttls_error is not None:
            raise type(self).starttls_error

    def login(self, user, password):
        self.calls.append(f"login:{user}")
        if type(self).login_error is not None:
            raise type(self).login_error

    def send_message(self, msg):
        self.calls.append("send")
        if type(self).send_error is not None:
            raise type(self).send_error
        return {}

    def quit(self):
        self.calls.append("quit")


@pytest.fixture()
def fake_smtp(monkeypatch):
    _FakeSMTP.instances = []
    for attr in ("connect_error", "starttls_error", "login_error", "send_error"):
        monkeypatch.setattr(_FakeSMTP, attr, None)
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _FakeSMTP)
    return _FakeSMTP


# ── SMTP: подключение и авторизация ─────────────────────────────────────────

def test_smtp_ssl_branch_uses_ssl_connection(fake_smtp):
    cfg = NotifyConfig(smtp_host="smtp.example", smtp_security="ssl", email_from="app@example.com")
    assert email_transport.smtp_mailer(cfg, EmailMessage()) == {}
    assert fake_smtp.instances[0].calls == ["send", "quit"]      # без starttls/login


def test_smtp_starttls_with_auth_logs_in(fake_smtp):
    cfg = NotifyConfig(smtp_host="smtp.example", smtp_security="starttls",
                       smtp_user="bot", smtp_password="x", email_from="app@example.com")
    email_transport.smtp_mailer(cfg, EmailMessage())
    assert fake_smtp.instances[0].calls == ["starttls", "login:bot", "send", "quit"]


def test_smtp_connect_failure_is_definite_error(fake_smtp):
    fake_smtp.connect_error = OSError("no route")
    with pytest.raises(TransportError, match="Почтовый сервер недоступен: OSError"):
        email_transport.smtp_mailer(CFG, EmailMessage())


def test_smtp_starttls_failure_is_definite_error(fake_smtp):
    fake_smtp.starttls_error = smtplib.SMTPException("tls broken")
    with pytest.raises(TransportError, match="Не удалось подключиться к почте: SMTPException"):
        email_transport.smtp_mailer(CFG, EmailMessage())


def test_smtp_auth_refused_is_definite_error(fake_smtp):
    fake_smtp.login_error = smtplib.SMTPAuthenticationError(535, b"bad credentials")
    cfg = NotifyConfig(smtp_host="smtp.example", smtp_user="bot", smtp_password="x")
    with pytest.raises(TransportError, match="отклонил авторизацию"):
        email_transport.smtp_mailer(cfg, EmailMessage())


@pytest.mark.parametrize(("error", "text"), [
    (smtplib.SMTPRecipientsRefused({}), "не принял получателей"),
    (smtplib.SMTPSenderRefused(550, b"no", "a@b.c"), "адрес отправителя"),
    (smtplib.SMTPDataError(554, b"rejected"), "отклонил письмо: SMTPDataError"),
])
def test_smtp_send_refusals_are_definite_errors(fake_smtp, error, text):
    fake_smtp.send_error = error
    with pytest.raises(TransportError, match=text):
        email_transport.smtp_mailer(CFG, EmailMessage())
    assert fake_smtp.instances[0].calls[-1] == "quit"            # соединение закрыто


# ── Сборка письма ────────────────────────────────────────────────────────────

def test_build_message_requires_recipients_and_sender():
    with pytest.raises(TransportError, match="Не указан получатель"):
        email_transport.build_message(CFG, to=[], subject="s", body="b")
    with pytest.raises(TransportError, match="адрес отправителя"):
        email_transport.build_message(NotifyConfig(smtp_host="h"), to=["a@b.c"], subject="s", body="b")


def test_build_message_attaches_files_with_mime_fallback():
    msg = email_transport.build_message(
        CFG, to=["a@b.c"], subject="s", body="b",
        attachments=[("план.png", b"1", "image/png"), ("акт", b"2", ""),
                     ("data.bin", b"3", "weird"), ("пусто", b"4", "image/")])
    parts = {p.get_filename(): p.get_content_type() for p in msg.iter_attachments()}
    assert parts == {"план.png": "image/png", "акт": "application/octet-stream",
                     "data.bin": "application/octet-stream", "пусто": "image/octet-stream"}


def test_send_mail_without_server_is_definite():
    with pytest.raises(TransportError, match="Почтовый сервер не задан"):
        email_transport.send_mail(NotifyConfig(email_from="app@example.com"),
                                  to=["a@b.c"], subject="s", body="b")


def test_send_mail_with_unmappable_refused_is_unknown():
    def mailer(cfg, msg):
        return {"stranger@example.com": (550, b"no")}

    with pytest.raises(UnknownDelivery, match="Не удалось сопоставить"):
        email_transport.send_mail(CFG, to=["a@b.c"], subject="s", body="b", mailer=mailer)


def test_send_mail_with_all_refused_is_definite():
    def mailer(cfg, msg):
        return {"a@b.c": (550, b"no"), "c@d.e": (550, b"no")}

    with pytest.raises(TransportError, match="не принял получателей письма: a@b.c, c@d.e"):
        email_transport.send_mail(CFG, to=["a@b.c", "c@d.e"], subject="s", body="b", mailer=mailer)


# ── Telegram: транспорт и разбор ответов ────────────────────────────────────

def test_http_sender_posts_files(monkeypatch, tmp_path):
    import httpx

    seen = {}

    def post(url, data=None, json=None, files=None, timeout=None):
        seen["files"] = files
        class R:
            def json(self):
                return {"ok": True, "result": {}}
        return R()

    monkeypatch.setattr(httpx, "post", post)
    out = telegram_transport.http_sender("http://x", {"chat_id": 1}, {"photo": ("n", b"1", "image/png")}, 5)
    assert out["ok"] is True and seen["files"] is not None


def test_http_sender_connect_error_is_definite(monkeypatch):
    import httpx

    def post(url, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(TransportError, match="Telegram недоступен: ConnectError") as err:
        telegram_transport.http_sender("http://x", {}, None, 5)
    assert not isinstance(err.value, UnknownDelivery)     # запрос не ушёл — повтор безопасен


def test_http_sender_non_json_reply_is_unknown(monkeypatch):
    import httpx

    class R:
        status_code = 502

        def json(self):
            raise ValueError("not json")

    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: R())
    with pytest.raises(UnknownDelivery, match="не-JSON \\(HTTP 502\\)"):
        telegram_transport.http_sender("http://x", {}, None, 5)


@pytest.mark.parametrize(("reply", "text"), [
    ({"ok": False, "error_code": 400, "description": {"text": "не строка"}}, "Telegram вернул ошибку"),
    ({"ok": False, "error_code": 401}, "отклонил токен бота"),
    ({"ok": False, "description": "Forbidden: bot was blocked by the user", "error_code": 403},
     "Получатель заблокировал бота"),
    ({"ok": False, "description": "Request Entity Too Large", "error_code": 413},
     "Файл больше лимита Telegram"),
    ({"ok": False, "description": "Bad Request: message thread not found", "error_code": 400},
     "Telegram: Bad Request: message thread not found"),
    ({"ok": False, "error_code": 500}, "Telegram вернул ошибку \\(код 500\\)"),
])
def test_friendly_error_texts(reply, text):
    bot = telegram_transport.TelegramBot("t", sender=lambda *a: reply)
    with pytest.raises(TransportError, match=text):
        bot.send_message(1, "привет")


@pytest.mark.parametrize("reply", ["строка", {"result": {}}, {"ok": "да"}])
def test_incomplete_bot_api_reply_is_unknown(reply):
    bot = telegram_transport.TelegramBot("t", sender=lambda *a: reply)
    with pytest.raises(UnknownDelivery, match="неполный ответ"):
        bot.get_me()


def test_send_media_part_without_file_returns_none(tmp_path):
    bot = telegram_transport.TelegramBot("t", sender=lambda *a: {"ok": True, "result": {"message_id": 1}})
    assert bot.send_media_part(1, "нет.png", tmp_path / "нет.png", "image/png") is None


@pytest.mark.parametrize("result", [{}, {"message_id": 0}, {"message_id": True}, {"message_id": "7"}])
def test_missing_message_id_is_unknown(result):
    bot = telegram_transport.TelegramBot("t", sender=lambda *a: {"ok": True, "result": result})
    with pytest.raises(UnknownDelivery, match="не вернул идентификатор"):
        bot.send_message(1, "привет")


def test_bot_requires_token():
    with pytest.raises(TransportError, match="Токен бота Telegram не задан"):
        telegram_transport.TelegramBot("  ")


def test_http_sender_without_httpx_gives_instruction(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "httpx", None)     # import httpx → ImportError
    with pytest.raises(TransportError, match="Не установлена зависимость httpx"):
        telegram_transport.http_sender("http://x", {}, None, 5)


def test_get_updates_collects_chat_catalog():
    seen = []

    def sender(url, payload, files, timeout):
        seen.append((url.rsplit("/", 1)[1], payload))
        return {"ok": True, "result": [{"update_id": 1}]}

    bot = telegram_transport.TelegramBot("t", sender=sender)
    assert bot.get_updates(limit=5) == [{"update_id": 1}]
    assert seen == [("getUpdates", {"limit": 5, "allowed_updates": []})]


def test_media_method_by_mime():
    assert telegram_transport._media_method("video/mp4") == ("sendVideo", "video")
    assert telegram_transport._media_method("image/png") == ("sendPhoto", "photo")
    assert telegram_transport._media_method("application/pdf") == ("sendDocument", "document")


# ── Outbox: края вложений и каналов ─────────────────────────────────────────

def test_attachments_of_skips_broken_ids_and_missing_files(db, tmp_path, monkeypatch):
    from app.core.media import Photo
    from app.modules.notify.application import dispatch

    monkeypatch.setattr("app.modules.notify.adapters.attachments.BASE_DIR", tmp_path)
    (tmp_path / "есть.png").write_bytes(b"1")
    real = Photo(kind="t", ref_id=1, path="есть.png", filename="")
    empty = Photo(kind="t", ref_id=1, path="")
    gone = Photo(kind="t", ref_id=1, path="нет.png")
    db.add_all([real, empty, gone])
    db.flush()
    try:
        out = dispatch.attachments_of(db, ["не число", None, real.id, empty.id, gone.id, 99999999])
        assert [(a.name, a.mime, a.photo_id) for a in out] == [("есть.png", "image/png", real.id)]
    finally:
        db.rollback()


def test_email_parts_skip_vanished_files(tmp_path):
    from app.modules.notify.adapters.attachments import email_parts
    from app.modules.notify.application.dispatch import Attachment

    real = tmp_path / "есть.png"
    real.write_bytes(b"1")
    parts = email_parts([Attachment(name="есть.png", path=real, mime="image/png", photo_id=1),
                          Attachment(name="нет.png", path=tmp_path / "нет.png", mime="image/png", photo_id=2)])
    assert parts == [("есть.png", b"1", "image/png")]


def test_telegram_over_limit_note_and_no_confirm(db):
    from app.modules.notify.application.dispatch import Attachment, _deliver_telegram

    sent = []

    class Client:
        def send_message(self, chat_id, text):
            sent.append(text)
            return 1

        def send_media_part(self, chat_id, name, path, mime):
            return 2

    files = [Attachment(name=f"{i}.png", path=None, mime="image/png", photo_id=i) for i in range(11)]
    _deliver_telegram(Client(), 1, "Текст", files, None, None)
    assert "вложений 11, к отправке выбраны первые 10" in sent[0]


def test_deliver_unknown_channel_is_transport_error():
    from app.modules.notify.application.dispatch import deliver

    with pytest.raises(TransportError, match="Неизвестный канал доставки: pigeon"):
        deliver(cfg=CFG, channel="pigeon", target="x", message="m")


def test_queue_group_without_channels_creates_no_rows(db):
    from app.modules.notify.application.dispatch import queue_group

    assert queue_group(db, domain="t", ref_id=1, actor_id=None, actor_name="",
                       group={"defects": []}, message="m") == []


def test_deliver_row_returns_none_when_claim_lost_at_final_update(db, monkeypatch):
    from app.modules.notify.adapters.orm import NotifyDispatch
    from app.modules.notify.adapters.outbox import SqlOutbox
    from app.modules.notify.application import dispatch

    row = NotifyDispatch(domain="t", ref_id=1, channel="telegram", target="-1", message="m",
                         status="sending", attempts=0)
    db.add(row)
    db.flush()
    monkeypatch.setattr(dispatch, "deliver", lambda **kw: "ext-1")
    monkeypatch.setattr(SqlOutbox, "update_claim", lambda *a, **kw: False)
    try:
        assert dispatch.deliver_row(db, row, cfg=CFG) is None
    finally:
        db.rollback()


def test_run_outbox_skips_row_claimed_by_other_sender(db, monkeypatch):
    from app.modules.notify.adapters.orm import NotifyDispatch
    from app.modules.notify.application import dispatch

    row = NotifyDispatch(domain="t", ref_id=1, channel="telegram", target="-1", message="m", status="queued")
    db.add(row)
    db.flush()                              # без commit: строка видна сессии и не утечёт к соседям
    monkeypatch.setattr(dispatch, "claim", lambda *a, **kw: False)
    try:
        assert dispatch.run_outbox(db, ids=[row.id], cfg=CFG) == []
    finally:
        db.rollback()


def test_outbox_job_without_news_logs_nothing(monkeypatch):
    from app.modules.notify.application import jobs

    monkeypatch.setattr(jobs, "fail_stale_sending", lambda db: 0)
    monkeypatch.setattr(jobs, "run_outbox", lambda db: [])
    assert jobs.outbox_job(None, {}) == {"stale": 0, "sent": 0}


def test_email_delivery_without_journal_reads_attachments(tmp_path):
    from app.bootstrap.registry import wire_delivery
    from app.modules.notify.application.dispatch import Attachment, deliver

    wire_delivery()

    path = tmp_path / "photo.png"
    path.write_bytes(b"photo")
    files = [Attachment(path.name, path, "image/png", 1)]
    sent = []

    def mailer(config, message):
        sent.extend(part.get_payload(decode=True) for part in message.iter_attachments())

    deliver(cfg=CFG, channel="email", target="test@example.invalid", message="Фото", attachments=files, mailer=mailer)
    assert sent == [b"photo"]
