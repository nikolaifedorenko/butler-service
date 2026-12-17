"""Разделение личных подтверждений и событий служебного каталога."""
import unittest

from pydantic import SecretStr

from app.modules.notify.domain.telegram import Group, PrivateStart, parse_update


class TelegramEvents(unittest.TestCase):
    def test_private(self):
        msg = {"chat": {"id": 22, "type": "private"}, "from": {"id": 22}, "text": "/start test_1"}
        self.assertEqual(parse_update({"message": msg}), PrivateStart(22, "test_1"))
        for change in ({"from": {"id": 23}}, {"text": "/start"}, {"text": "/start test extra"},
                       {"from": None}, {"text": 123}, {"chat": {"id": -22, "type": "private"}}):
            self.assertIsNone(parse_update({"message": msg | change}))
        self.assertIsNone(parse_update({"edited_message": msg}))

    def test_group(self):
        group = {"id": -101, "type": "supergroup", "title": "Лобби", "username": "hall"}
        msg = {"chat": group, "text": "/start test_1", "date": 100}
        self.assertEqual(parse_update({"message": msg}), Group(-101, "supergroup", "Лобби", "hall", 100, None))
        self.assertEqual(parse_update({"channel_post": msg | {"new_chat_title": "Бар"}}).title, "Бар")
        for status, active in (("left", False), ("kicked", False), ("administrator", True),
                               ("member", True), ("restricted", False)):
            event = parse_update({"my_chat_member": msg | {"new_chat_member": {"status": status}}})
            self.assertIs(event.available, active)

    def test_invalid(self):
        for update in (None, {}, {"message": []}, {"message": {"chat": None}},
                       {"message": {"chat": {"id": False, "type": "private"}}},
                       {"message": {"chat": {"id": -1, "type": "unknown"}}},
                       {"message": {"chat": {"id": 1, "type": "group"}}},
                       {"message": {"chat": {"id": -1, "type": "group"}}},
                       {"my_chat_member": {"chat": {"id": -1, "type": "group"}, "date": 1}}):
            self.assertIsNone(parse_update(update))


def test_hook_access(admin_client, monkeypatch):
    import secrets

    from app.core.config import settings

    path = "/api/notify/telegram/webhook"
    name = "X-Telegram-Bot-Api-Secret-Token"
    monkeypatch.setattr(settings, "telegram_webhook_secret", SecretStr(""))
    assert admin_client.post(path, json={}).status_code == 403
    secret = secrets.token_urlsafe()
    monkeypatch.setattr(settings, "telegram_webhook_secret", SecretStr(secret))
    assert admin_client.post(path, headers={name: "wrong"}, content=b"{").status_code == 403
    assert admin_client.post(path, headers={name: secret}, content=b"{").status_code == 400
    assert admin_client.post(path, headers={name: secret}, json={"update_id": True}).status_code == 400
    assert admin_client.post(path, headers={name: secret}, json={"update_id": 5}).status_code == 204


def test_membership_order(admin_client, monkeypatch):
    import secrets

    from app.core.config import settings

    secret = secrets.token_urlsafe()
    monkeypatch.setattr(settings, "telegram_webhook_secret", SecretStr(secret))
    base = secrets.randbelow(2**40)
    cid = -base - 1

    def send(n, status, title):
        payload = {"chat": {"id": cid, "type": "group", "title": title}, "date": 200}
        if status:
            payload["new_chat_member"] = {"status": status}
        response = admin_client.post("/api/notify/telegram/webhook",
                                     headers={"X-Telegram-Bot-Api-Secret-Token": secret},
                                     json={"update_id": base + n, "my_chat_member" if status else "message": payload})
        assert response.status_code == 204
        return next(c for c in admin_client.get("/api/notify/chats").json()["chats"] if c["chat_id"] == cid)

    assert send(1, "member", "Служба")["available"]
    assert send(4, None, "Новый зал")["title"] == "Новый зал"
    assert not send(3, "left", "Зал")["available"]
    assert not send(2, "member", "Первый зал")["available"]
    assert send(4, None, "Дубликат")["title"] == "Новый зал"
    assert send(5, "administrator", "Зал")["available"]


def test_personal_chat_is_not_a_service_target():
    import pytest

    from app.modules.notify.application import NotifyConfig, deliver
    from app.modules.notify.ports.transports import TransportError

    with pytest.raises(TransportError, match="личный чат"):
        deliver(cfg=NotifyConfig(), channel="telegram", target="555", message="Служебная запись")


def test_private_start_is_atomic(db, monkeypatch):
    import secrets

    import pytest

    from app.modules.notify.application import chats

    update_id = secrets.randbits(48)
    event = PrivateStart(555, "test")
    calls = []

    def receive(session, token, chat_id, moment):
        assert session is db
        calls.append((token, chat_id))
        if len(calls) == 1:
            raise RuntimeError("ошибка записи")
        return True

    monkeypatch.setattr(chats, "_confirm", receive)
    with pytest.raises(RuntimeError, match="ошибка записи"):
        chats.receive(db, update_id, event)
    chats.receive(db, update_id, event)
    chats.receive(db, update_id, event)
    assert calls == [("test", 555)] * 2


def test_webhook_schema():
    from fastapi import FastAPI

    from app.modules.notify.interface.notify_api import router

    app = FastAPI()
    app.include_router(router)
    operation = app.openapi()["paths"]["/api/notify/telegram/webhook"]["post"]
    assert operation["parameters"][0]["name"] == "X-Telegram-Bot-Api-Secret-Token"
    assert operation["requestBody"]["content"]["application/json"]["schema"]["required"] == ["update_id"]
    assert {"204", "400", "403"} <= operation["responses"].keys()
