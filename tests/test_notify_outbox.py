"""Outbox рассылки.

Строка журнала пишется до сети: queued → sending → sent | failed. Здесь закреплено:
  * упал процесс после постановки в очередь — фоновый отправщик доставит один раз;
  * упал посреди доставки (строка в sending) — повторно не шлём, помечаем
    «статус неизвестен» для ручного повтора;
  * строку берёт в отправку только один отправитель (двойной повтор → 409).
Сеть подменяется: deliver перехвачен.
"""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import delete

DOMAIN = "outbox-test"


@pytest.fixture()
def calls(monkeypatch):
    sent: list[str] = []

    def fake_deliver(**kwargs):
        sent.append(kwargs["target"])
        return f"ext-{len(sent)}"

    monkeypatch.setattr("app.modules.notify.application.dispatch.deliver", fake_deliver)
    return sent


@pytest.fixture()
def rows(db):
    from app.modules.notify.adapters.orm import NotifyDispatch

    def make(status: str, **kw) -> int:
        row = NotifyDispatch(domain=DOMAIN, ref_id=1, channel="telegram", target=kw.pop("target", "-1001"),
                             message="Текст", status=status, attempts=kw.pop("attempts", 0), **kw)
        db.add(row)
        db.commit()
        return row.id

    yield make
    db.rollback()
    db.execute(delete(NotifyDispatch).where(NotifyDispatch.domain == DOMAIN))
    db.commit()


def _row(db, row_id):
    from app.modules.notify.adapters.orm import NotifyDispatch

    db.expire_all()
    return db.get(NotifyDispatch, row_id)


def test_queued_after_crash_is_delivered_once_by_background(db, rows, calls):
    from app.modules.notify.application.dispatch import run_outbox

    rid = rows("queued", target="-1002")        # запрос поставил в очередь и упал до сети
    run_outbox(db, ids=None, cfg=object())      # фоновая доотправка
    run_outbox(db, ids=None, cfg=object())      # следующий раунд — уже нечего слать
    assert calls == ["-1002"]
    row = _row(db, rid)
    assert row.status == "sent" and row.attempts == 1 and row.external_id == "ext-1"


def test_stuck_sending_is_not_resent_but_marked_unknown(db, rows, calls):
    from app.core.time import now
    from app.modules.notify.application.dispatch import UNKNOWN_DELIVERY, fail_stale_sending, run_outbox

    old = rows("sending", sending_at=now() - dt.timedelta(hours=1))   # упал посреди доставки
    fresh = rows("sending", sending_at=now())                         # доставка идёт сейчас
    assert fail_stale_sending(db) >= 1
    run_outbox(db, ids=None, cfg=object())
    assert calls == []                                    # дубля службе нет
    row = _row(db, old)
    assert row.status == "failed" and row.error == UNKNOWN_DELIVERY and row.attempts == 1
    assert _row(db, fresh).status == "sending"            # идущую доставку не трогаем


def test_row_is_claimed_by_one_sender_only(db, rows):
    from app.modules.notify.application.dispatch import claim

    rid = rows("queued")
    assert claim(db, rid, "queued") is True
    assert claim(db, rid, "queued") is False              # фон, другой воркер, двойной клик
    assert _row(db, rid).status == "sending" and _row(db, rid).sending_at is not None


def test_resend_twice_second_is_409(admin_client, db, rows, calls):
    rid = rows("failed", attempts=1, error="chat not found")
    first = admin_client.post(f"/api/notify/dispatches/{rid}/resend")
    assert first.status_code == 200 and first.json()["dispatch"]["status"] == "sent", first.text
    assert admin_client.post(f"/api/notify/dispatches/{rid}/resend").status_code == 409
    assert len(calls) == 1
    queued = rows("queued")
    assert admin_client.post(f"/api/notify/dispatches/{queued}/resend").status_code == 409


def test_telegram_delivers_complete_long_unicode_text(db, rows, monkeypatch):
    from app.modules.notify.application.config import NotifyConfig
    from app.modules.notify.application.dispatch import run_outbox

    chunks = []

    def send(url, payload, files, timeout):
        chunks.append(payload["text"])
        return {"ok": True, "result": {"message_id": 70 + len(chunks)}}

    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", send)
    text = "а" * 4095 + "🛎" + "б" * 4096 + "\nПоследняя строка"
    rid = rows("queued")
    row = _row(db, rid)
    row.message = text
    db.commit()

    run_outbox(db, ids=[rid], cfg=NotifyConfig(telegram_token="test"))

    assert "".join(chunks) == text
    assert all(0 < len(chunk.encode("utf-16-le")) // 2 <= 4096 for chunk in chunks)
    assert _row(db, rid).status == "sent"
    assert _row(db, rid).external_id == "71"


def test_telegram_resend_skips_committed_text_and_media(db, rows, admin_client, monkeypatch, tmp_path):
    from app.core.db import SessionLocal
    from app.core.media import Photo
    from app.modules.notify.adapters.orm import NotifyDispatch
    from app.modules.notify.application.config import NotifyConfig
    from app.modules.notify.application.dispatch import run_outbox

    conf = NotifyConfig(telegram_token="test")
    calls = []
    rid = rows("queued")
    photo_ids = []
    for name in ("door.png", "window.png"):
        (tmp_path / name).write_bytes(b"image")
        photo = Photo(kind=DOMAIN, ref_id=rid, path=name)
        db.add(photo)
        db.flush()
        photo_ids.append(photo.id)
    row = _row(db, rid)
    row.media = photo_ids
    row.message = "а" * 4096 + "Последняя строка"
    db.commit()
    reject_window = True

    def send(url, payload, files, timeout):
        if not files:
            calls.append(payload["text"])
        else:
            name = files["photo"][0]
            calls.append(name)
            if reject_window and name == "window.png":
                with SessionLocal() as observer:
                    observed = observer.get(NotifyDispatch, rid)
                    assert observed.status == "sending"
                    assert observed.external_id == "81"
                    assert observed.media_count == 1
                    assert observed.telegram_progress["receipts"] == {"text:0": 81, "text:1": 82, "media:0": 83}
                return {"ok": False, "error_code": 400, "description": "file is too big"}
        return {"ok": True, "result": {"message_id": 80 + len(calls)}}

    monkeypatch.setattr("app.modules.notify.adapters.attachments.BASE_DIR", tmp_path)
    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", send)
    monkeypatch.setattr("app.modules.notify.application.settings.load_config", lambda db: conf)
    try:
        run_outbox(db, ids=[rid], cfg=conf)
        failed = _row(db, rid)
        assert failed.status == "failed" and "50 МБ" in failed.error
        assert failed.media_count == 1
        # A previously confirmed file may go away before a manual retry.
        (tmp_path / "door.png").unlink()
        reject_window = False
        window = tmp_path / "window.png"
        window.unlink()

        missing = admin_client.post(f"/api/notify/dispatches/{rid}/resend")
        assert missing.status_code == 200, missing.text
        absent = missing.json()["dispatch"]
        assert absent["status"] == "failed" and absent["can_retry"]
        assert "Вложение" in absent["error"] and "недоступно" in absent["error"]
        assert absent["media_count"] == 1 and absent["external_id"] == "81"
        assert len(calls) == 4

        window.write_bytes(b"image")
        retry = admin_client.post(f"/api/notify/dispatches/{rid}/resend")
        assert retry.status_code == 200, retry.text
        assert calls == ["а" * 4096, "Последняя строка", "door.png", "window.png", "window.png"]
        dispatch = retry.json()["dispatch"]
        assert dispatch["status"] == "sent" and dispatch["attempts"] == 3
        assert dispatch["media_count"] == 2 and dispatch["external_id"] == "81"
    finally:
        db.rollback()
        db.execute(delete(Photo).where(Photo.id.in_(photo_ids)))
        db.commit()


def test_telegram_read_timeout_reports_unknown_outcome(db, rows, monkeypatch):
    import httpx

    from app.modules.notify.application.config import NotifyConfig
    from app.modules.notify.application.dispatch import dispatch_dict, run_outbox

    calls = []

    def send(url, **kwargs):
        calls.append(kwargs["json"]["text"])
        raise httpx.ReadTimeout("response lost after acceptance")

    monkeypatch.setattr(httpx, "post", send)
    rid = rows("queued")
    cfg = NotifyConfig(telegram_token="test")
    run_outbox(db, ids=[rid], cfg=cfg)
    run_outbox(db, ids=[rid], cfg=cfg)

    journal = dispatch_dict(_row(db, rid))
    assert calls == ["Текст"]
    assert journal["status"] == "failed" and journal["status_title"] == "итог неизвестен"
    assert "неизвестен" in journal["error"] and "Проверьте у получателя" in journal["error"]
    assert journal["external_id"] == ""


def test_telegram_worker_expiry_preserves_receipts_without_replaying(db, rows, monkeypatch):
    from app.core.db import SessionLocal
    from app.core.time import now
    from app.modules.notify.application.config import NotifyConfig
    from app.modules.notify.application.dispatch import fail_stale_sending, run_outbox

    # The cleanup worker expires the attempt while the sender still awaits a reply.
    sent = []

    def send(url, payload, files, timeout):
        sent.append(payload["text"])
        if len(sent) == 2:
            with SessionLocal() as cleanup:
                row = _row(cleanup, rid)
                row.sending_at = now() - dt.timedelta(hours=1)
                cleanup.commit()
                fail_stale_sending(cleanup)
        return {"ok": True, "result": {"message_id": 90 + len(sent)}}

    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", send)
    rid = rows("queued")
    _row(db, rid).message = "а" * 4096 + "б" * 4096 + "Последняя строка"
    db.commit()
    conf = NotifyConfig(telegram_token="test")
    run_outbox(db, ids=[rid], cfg=conf)
    run_outbox(db, ids=[rid], cfg=conf)

    assert sent == ["а" * 4096, "б" * 4096]
    row = _row(db, rid)
    assert row.status == "failed" and "неизвестен" in row.error
    assert row.attempts == 1 and row.external_id == "91"


def test_partial_mail_keeps_only_pending_recipients_across_timeout(db, rows, admin_client, monkeypatch):
    """После частичного приёма неизвестный итог касается лишь оставшихся адресов."""
    from app.modules.notify.application.config import NotifyConfig
    from app.modules.notify.application.dispatch import is_definite_failure, run_outbox
    from app.modules.notify.ports.transports import UnknownDelivery

    cfg = NotifyConfig(smtp_host="smtp.example.invalid", email_from="sender@example.invalid")
    first, second, copy = "one@example.invalid", "two@example.invalid", "copy@example.invalid"
    rid = rows("queued", target=f"{first}, {second}, {first}", cc=[first, copy, copy])
    row = _row(db, rid)
    row.channel = "email"
    db.commit()
    sent = []

    def mailer(config, msg):
        sent.append((str(msg["To"] or ""), str(msg["Cc"] or ""), str(msg["Message-ID"])))
        if len(sent) == 1:
            return {second: (450, b"busy"), copy: (450, b"busy")}
        if len(sent) == 2:
            return {copy: (450, b"busy")}
        if len(sent) == 3:
            raise UnknownDelivery("Ответ после DATA не получен")
        return {}

    monkeypatch.setattr("app.modules.notify.adapters.transports.email.smtp_mailer", mailer)
    monkeypatch.setattr("app.modules.notify.application.settings.load_config", lambda db: cfg)
    run_outbox(db, ids=[rid], cfg=cfg)
    assert _row(db, rid).smtp_pending == [second, copy]
    url = f"/api/notify/dispatches/{rid}/resend"
    for attempt, title in enumerate(["частично отправлено", "итог неизвестен", "отправлено"], start=2):
        result = admin_client.post(url)
        assert result.status_code == 200, result.text
        dispatch = result.json()["dispatch"]
        assert dispatch["attempts"] == attempt and dispatch["status_title"] == title
        assert dispatch["external_id"] == sent[0][2]
        assert dispatch["can_retry"] == (attempt < 4)
        row = _row(db, rid)
        assert not is_definite_failure(row)
        assert row.smtp_pending == ([copy] if attempt < 4 else [])
        assert run_outbox(db, ids=[rid], cfg=cfg) == []
    assert admin_client.post(url).status_code == 409
    assert [(to, cc) for to, cc, _ in sent] == [(f"{first}, {second}", copy), (second, copy), ("", copy), ("", copy)]


def test_telegram_unknown_part_has_priority_over_receipts(db, rows, admin_client, monkeypatch):
    """Потеря ответа после первой квитанции не аннулирует её и не разрешает автоматический повтор."""
    from app.modules.notify.application.config import NotifyConfig
    from app.modules.notify.application.dispatch import dispatch_dict, is_definite_failure, run_outbox
    from app.modules.notify.ports.transports import TransportError, UnknownDelivery

    cfg = NotifyConfig(telegram_token="test")
    rid = rows("queued")
    first, tail = "я" * 4096, "Вторая часть"
    _row(db, rid).message = first + tail
    db.commit()
    calls = []

    def sender(url, payload, files, timeout):
        calls.append(payload["text"])
        if len(calls) == 2:
            raise UnknownDelivery("Разрыв связи")
        if len(calls) == 3:
            raise TransportError("Отказ второй части")
        return {"ok": True, "result": {"message_id": 300 + len(calls)}}

    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", sender)
    monkeypatch.setattr("app.modules.notify.application.settings.load_config", lambda db: cfg)
    run_outbox(db, ids=[rid], cfg=cfg)
    row = _row(db, rid)
    assert dispatch_dict(row)["status_title"] == "итог неизвестен"
    assert row.telegram_progress["receipts"] == {"text:0": 301}
    assert not is_definite_failure(row)
    assert run_outbox(db, ids=[rid], cfg=cfg) == []
    refused = admin_client.post(f"/api/notify/dispatches/{rid}/resend").json()["dispatch"]
    assert refused["status_title"] == "итог неизвестен" and "Отказ второй части" in refused["error"]
    assert _row(db, rid).telegram_progress["receipts"] == {"text:0": 301}
    result = admin_client.post(f"/api/notify/dispatches/{rid}/resend")
    assert result.status_code == 200, result.text
    dispatch = result.json()["dispatch"]
    assert dispatch["status"] == "sent" and dispatch["external_id"] == "301"
    assert calls == [first, tail, tail, tail]
    assert _row(db, rid).telegram_progress["receipts"] == {"text:0": 301, "text:1": 304}


def test_failed_retry_hook_rolls_back_claim(db, rows, monkeypatch):
    from app.core.db import SessionLocal
    from app.modules.notify.application import dispatch

    rid = rows("failed", attempts=1, items=[{"id": 47}])
    _row(db, rid).group_id = rid
    db.commit()

    def refuse(session, group_id, item_ids):
        assert session is db and group_id == rid and item_ids == [47]
        assert _row(session, rid).status == "sending"
        raise RuntimeError("пункты уже заняты")

    monkeypatch.setitem(dispatch._group_hooks, DOMAIN, dispatch.GroupHooks(lambda *_: None, refuse))
    with pytest.raises(RuntimeError, match="пункты уже заняты"):
        dispatch.claim(db, rid, "failed")
    with SessionLocal() as observer:
        saved = _row(observer, rid)
        assert saved.status == "failed" and saved.attempts == 1 and saved.sending_at is None


def test_each_claim_and_result_are_visible_before_next_delivery(db, rows, monkeypatch):
    from app.core.db import SessionLocal
    from app.modules.notify.application import dispatch

    first = rows("queued", target="-101")
    second = rows("queued", target="-102")
    observed = []

    def inspect(**kwargs):
        with SessionLocal() as observer:
            observed.append((kwargs["target"], _row(observer, first).status, _row(observer, second).status))
        return "42"

    monkeypatch.setattr(dispatch, "deliver", inspect)
    assert dispatch.run_outbox(db, ids=[], cfg=object()) == []
    dispatch.run_outbox(db, ids=[second, first], cfg=object())
    assert observed == [("-101", "sending", "queued"), ("-102", "sent", "sending")]
    with SessionLocal() as observer:
        assert _row(observer, second).status == "sent"


@pytest.mark.parametrize("partial", [False, True])
def test_email_journal_counts_only_readable_parts(db, rows, tmp_path, monkeypatch, partial):
    """Между выборкой вложений и чтением исчез один файл. Счётчик берётся из самого письма."""
    from app.modules.notify.application import dispatch
    from app.modules.notify.application.config import NotifyConfig

    real = tmp_path / "ok.png"
    real.write_bytes(b"picture")
    files = [dispatch.Attachment(path.name, path, "image/png", i)
             for i, path in enumerate((real, tmp_path / "missing.png"))]
    monkeypatch.setattr(dispatch, "attachments_of", lambda db, ids: files)
    rid = rows("queued", target="one@example.invalid,two@example.invalid", media=[0, 1], media_count=2)
    row = _row(db, rid)
    row.channel = "email"
    db.commit()
    cfg = NotifyConfig(smtp_host="smtp.example.invalid", email_from="sender@example.invalid")
    sent = []

    def mailer(config, message):
        sent.append([part.get_filename() for part in message.iter_attachments()])
        return {"two@example.invalid": (450, b"busy")} if partial else {}

    dispatch.run_outbox(db, ids=[rid], cfg=cfg, mailer=mailer)
    assert sent == [["ok.png"]]
    saved = _row(db, rid)
    assert saved.status == ("failed" if partial else "sent")
    assert dispatch.dispatch_dict(saved)["media_count"] == len(sent[0])


@pytest.mark.parametrize("channel", ["email", "telegram"])
def test_retry_after_unknown_waits_for_success(db, rows, admin_client, monkeypatch, channel):
    """Явный отказ повтора не доказывает, что первая отправка не дошла."""
    from app.modules.notify.application.dispatch import UNKNOWN_PREFIX, is_definite_failure, run_outbox
    from app.modules.notify.ports.transports import PartialMailDelivery, TransportError, UnknownDelivery

    rid = rows("queued")
    row = _row(db, rid)
    row.channel = channel
    db.commit()
    errors = [UnknownDelivery("Тайм-аут"), TransportError("Первый отказ"), TransportError("Второй отказ")]
    if channel == "email":
        errors.append(PartialMailDelivery("accepted", ["other@example.invalid"]))
    pending = []

    def transport(**kwargs):
        pending.append(list(kwargs["smtp_pending"]))
        if errors:
            raise errors.pop(0)
        return "ok"

    monkeypatch.setattr("app.modules.notify.application.dispatch.deliver", transport)
    run_outbox(db, ids=[rid], cfg=object())
    url = f"/api/notify/dispatches/{rid}/resend"
    while errors:
        cause = str(errors[0])
        reply = admin_client.post(url)
        assert reply.status_code == 200, reply.text
        result = reply.json()["dispatch"]
        assert result["status_title"] == "итог неизвестен"
        assert result["error"].count(UNKNOWN_PREFIX) == 1
        assert cause in result["error"] and "Проверьте у получателя" in result["error"]
        assert "Тайм-аут" not in result["error"]
        assert not is_definite_failure(_row(db, rid))
        assert run_outbox(db, ids=[rid], cfg=object()) == []
    final = admin_client.post(url).json()["dispatch"]
    assert final["status"] == "sent" and not final["error"] and not final["can_retry"]
    assert pending[-1] == (["other@example.invalid"] if channel == "email" else [])


def test_queued_group_lost_bot_before_delivery(db, rows, calls, admin_client, monkeypatch):
    from app.modules.notify.application.dispatch import run_outbox
    from app.modules.notify.models import NotifyChat

    chat = NotifyChat(chat_id=-81503, available=False)
    db.add(chat)
    rid = rows("queued", target="-81503")
    try:
        monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender",
                            lambda *a: pytest.fail("Запрещена попытка отправки в недоступную группу"))
        run_outbox(db, ids=[rid], cfg=object())
        assert not calls and _row(db, rid).status == "failed"
        assert admin_client.post("/api/notify/telegram/test", json={"chat_id": -81503}).status_code == 400
        chat.available = True
        db.commit()
        assert admin_client.post(f"/api/notify/dispatches/{rid}/resend").status_code == 200
        assert calls == ["-81503"]
    finally:
        db.delete(chat)
        db.commit()
