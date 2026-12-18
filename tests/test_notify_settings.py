"""Общий слой доставки (этап 4): «Настройки → Чаты и Почта», каталог чатов, шаблоны.

Доставка — общая функциональность приложения, поэтому экран настроек живёт в
«Настройках» (право settings.edit), а не в справочнике ночного обхода.

Что проверяется:
  * права: параметры доставки видят admin/manager, меняет администратор с кодом;
    каталог чатов доступен и старшему батлеру — он закрепляет чаты за службами;
  * секреты не покидают сервер: в ответах маска, в аудит пишутся имена ключей;
    пустое поле секрета = «не менять», явное "clear" = очистить;
  * Telegram: getMe (проверка токена, в т.ч. ещё не сохранённого), Webhook →
    общий каталог чатов, тестовое сообщение; ошибки транспорта → 502 без токена;
  * почта: тестовое письмо через подменённый SMTP (From/To/Subject/Message-ID),
    отказ при незаполненных параметрах;
  * шаблоны: свои у каждого раздела, предпросмотр, проверка плейсхолдеров,
    возврат к тексту по умолчанию;
  * закрепление чата за службой делает её готовой к отправке в чат;
  * отсутствие httpx (старое venv) — 502 с инструкцией, не 500; зависимость
    транспорта объявлена в основных зависимостях, а не только в dev-группе.

Сеть в тестах подменяется: sender/mailer транспорта — заглушки.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.notify_factor import put_config

TOKEN = "1234567890:AAEtestTESTtestTESTtestTESTtestTEST"


@pytest.fixture()
def fake_telegram(monkeypatch):
    """Подмена HTTP-вызова Bot API: возвращает заготовленные ответы и пишет запросы."""
    calls: list[dict] = []
    queue: dict[str, dict] = {}

    def sender(url, payload, files, timeout):
        method = url.rsplit("/", 1)[-1]
        calls.append({"url": url, "method": method, "payload": payload, "files": files,
                      "timeout": timeout})
        if method in queue:
            return queue[method]
        return {"ok": True, "result": []}

    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", sender)
    return {"calls": calls, "queue": queue}


@pytest.fixture()
def fake_smtp(monkeypatch):
    """Подмена SMTP: письма не уходят, но сохраняются для проверок."""
    sent: list[dict] = []

    def mailer(cfg, msg):
        sent.append({"host": cfg.smtp_host, "port": cfg.smtp_port, "security": cfg.smtp_security,
                     "from": msg["From"], "to": msg["To"], "cc": msg["Cc"],
                     "subject": msg["Subject"], "body": msg.get_content(),
                     "message_id": msg["Message-ID"], "attachments": len(list(msg.iter_attachments()))})

    monkeypatch.setattr("app.modules.notify.adapters.transports.email.smtp_mailer", mailer)
    return sent


def _config(client) -> dict:
    r = client.get("/api/notify/config")
    assert r.status_code == 200, r.text
    return r.json()


def _put(client, **values) -> dict:
    r = put_config(client, json=values)
    assert r.status_code == 200, r.text
    return r.json()


def _service(client, name: str = "Техническая служба") -> dict:
    r = client.get("/api/night/services")
    assert r.status_code == 200, r.text
    return next(s for s in r.json()["services"] if s["name"] == name)


# ══════════════════════════════ права доступа ══════════════════════════════

def test_parametry_dostavki_tolko_s_pravom_settings_edit(employee_client, manager_client,
                                                         admin_client):
    """Просмотр параметров — администратору и менеджеру объекта; супервайзеру нельзя."""
    for c in (employee_client, manager_client):
        assert c.get("/api/notify/config").status_code == 403
        assert c.put("/api/notify/config", json={"notify_smtp_host": "x"}).status_code == 403
        assert c.get("/api/notify/templates").status_code == 403
    assert admin_client.get("/api/notify/config").status_code == 200
    # каталог чатов нужен справочнику служб — он доступен и старшему батлеру
    assert manager_client.get("/api/notify/chats").status_code == 200
    assert employee_client.get("/api/notify/chats").status_code == 403


# ═══════════════════════════ секреты и сохранение ═══════════════════════════

def test_sekrety_maskiruyutsya_i_ne_popadayut_v_audit(admin_client, db):
    _put(admin_client, notify_telegram_token=TOKEN, notify_smtp_password="p@ssw0rd-secret")
    cfg = _config(admin_client)["config"]
    assert cfg["telegram"]["token_set"] is True
    assert cfg["telegram"]["token_masked"].endswith(TOKEN[-4:])
    assert TOKEN not in str(cfg) and "p@ssw0rd-secret" not in str(cfg)
    assert cfg["email"]["password_set"] is True

    # в аудит попадают имена изменённых ключей, а не значения
    from sqlalchemy import select

    from app.core.audit import AuditLog
    rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "notify_config_update")
                           .order_by(AuditLog.id.desc()).limit(3)))
    assert rows, "изменение настроек доставки не попало в аудит"
    blob = " ".join(json.dumps(r.payload, ensure_ascii=False) for r in rows)
    assert TOKEN not in blob and "p@ssw0rd-secret" not in blob
    assert "notify_telegram_token" in blob

    # очистка секретов — явной командой, а не пустым полем
    _put(admin_client, notify_telegram_token="")            # «не менять»
    assert _config(admin_client)["config"]["telegram"]["token_set"] is True
    _put(admin_client, notify_telegram_token="clear", notify_smtp_password="clear")
    cfg = _config(admin_client)["config"]
    assert cfg["telegram"]["token_set"] is False and cfg["email"]["password_set"] is False


def test_parametry_pochty_i_validaciya(admin_client):
    r = put_config(admin_client, json={"notify_smtp_security": "tls-или-что-то"})
    assert r.status_code == 400 and "none" in r.json()["detail"], r.text

    _put(admin_client, notify_smtp_host="smtp.resort.local", notify_smtp_port="2525",
         notify_smtp_security="none", notify_email_from="butler@resort.local",
         notify_email_reply_to="night@resort.local", notify_timeout="30")
    cfg = _config(admin_client)["config"]
    assert cfg["email"]["host"] == "smtp.resort.local" and cfg["email"]["port"] == 2525
    assert cfg["email"]["security"] == "none" and cfg["email"]["from"] == "butler@resort.local"
    assert cfg["timeout"] == 30
    assert cfg["ready"]["email"] is True          # сервер + отправитель заданы
    assert cfg["ready"]["telegram"] is False      # токен очищен предыдущим тестом

    # порт вне диапазона приводится к границе, а не роняет сохранение
    _put(admin_client, notify_smtp_port="999999")
    assert _config(admin_client)["config"]["email"]["port"] == 65535
    _put(admin_client, notify_smtp_port="2525")


# ═══════════════════════════════ Telegram ═══════════════════════════════

def test_proverka_tokena_getme(admin_client, fake_telegram):
    fake_telegram["queue"]["getMe"] = {"ok": True, "result": {"id": 77, "username": "mria_bot",
                                                              "first_name": "Мрия"}}
    # проверяем токен, который ещё не сохранён
    r = admin_client.post("/api/notify/telegram/check", json={"token": TOKEN})
    assert r.status_code == 200, r.text
    assert r.json()["bot"]["username"] == "mria_bot"
    call = fake_telegram["calls"][-1]
    assert call["method"] == "getMe" and TOKEN in call["url"]

    # ошибка Telegram → 502 с понятным текстом и БЕЗ токена
    fake_telegram["queue"]["getMe"] = {"ok": False, "error_code": 401, "description": "Unauthorized"}
    r = admin_client.post("/api/notify/telegram/check", json={"token": TOKEN})
    assert r.status_code == 502, r.text
    assert "401" in r.json()["detail"] and TOKEN not in r.json()["detail"]


def test_katalog_chatov_iz_webhook(admin_client, manager_client, fake_telegram, monkeypatch):
    import secrets

    from pydantic import SecretStr

    from app.core.config import settings

    secret = secrets.token_urlsafe()
    monkeypatch.setattr(settings, "telegram_webhook_secret", SecretStr(secret))
    for kind, chat in [
        ("message", {"id": -1001234567890, "type": "supergroup", "title": "Техслужба · Мрия",
                     "username": "tech_mria"}),
        ("channel_post", {"id": -1009998887776, "type": "channel", "title": "Ночные батлеры"}),
        ("message", {"id": 555, "type": "private", "first_name": "Иван"}),
    ]:
        r = admin_client.post("/api/notify/telegram/webhook",
                              headers={"X-Telegram-Bot-Api-Secret-Token": secret},
                              json={"update_id": secrets.randbits(48), kind: {"chat": chat, "date": 100}})
        assert r.status_code == 204
    chats = manager_client.get("/api/notify/chats").json()["chats"]
    by_id = {c["chat_id"]: c for c in chats}
    assert by_id[-1001234567890]["title"] == "Техслужба · Мрия"
    assert by_id[-1001234567890]["username"] == "tech_mria"
    assert by_id[-1001234567890]["kind"] == "supergroup"
    assert by_id[-1009998887776]["kind"] == "channel"
    assert 555 not in by_id
    assert admin_client.post("/api/notify/telegram/test", json={"chat_id": 555}).status_code == 400
    body = admin_client.post("/api/notify/telegram/chats").json()
    assert body == {"ok": True, "added": 0, "seen": len(chats), "total": len(chats), "chats": chats}
    assert not fake_telegram["calls"]


def test_testovoe_soobshchenie_v_chat(admin_client, fake_telegram):
    _put(admin_client, notify_telegram_token=TOKEN)
    fake_telegram["queue"]["sendMessage"] = {"ok": True, "result": {"message_id": 42}}
    r = admin_client.post("/api/notify/telegram/test", json={"chat_id": -1001234567890})
    assert r.status_code == 200 and r.json()["message_id"] == 42, r.text
    call = fake_telegram["calls"][-1]
    assert call["payload"]["chat_id"] == -1001234567890
    assert "butler-service" in call["payload"]["text"]

    # чат не найден (бота не добавили в группу) — понятная ошибка, не 500
    fake_telegram["queue"]["sendMessage"] = {"ok": False, "error_code": 400,
                                             "description": "Bad Request: chat not found"}
    r = admin_client.post("/api/notify/telegram/test", json={"chat_id": -1})
    assert r.status_code == 502 and "не добавлен" in r.json()["detail"], r.text


def test_testovoe_soobshchenie_s_dlinnym_tekstom(admin_client, fake_telegram):
    _put(admin_client, notify_telegram_token=TOKEN)
    fake_telegram["queue"]["sendMessage"] = {"ok": True, "result": {"message_id": 42}}
    message = "а" * 4096 + "Последняя строка"
    response = admin_client.post("/api/notify/telegram/test", json={"chat_id": -1, "text": message})
    assert response.status_code == 200, response.text
    assert response.json()["message_id"] == 42
    assert [call["payload"]["text"] for call in fake_telegram["calls"]] == ["а" * 4096, "Последняя строка"]


def test_bez_tokena_dostavka_ne_vyzyvaet_set(admin_client, fake_telegram):
    _put(admin_client, notify_telegram_token="clear")
    r = admin_client.post("/api/notify/telegram/test", json={"chat_id": -1})
    assert r.status_code == 502 and "токен" in r.json()["detail"].lower(), r.text
    assert not fake_telegram["calls"], "без токена запрос в сеть всё же ушёл"


# ═════════════════════════════════ почта ═════════════════════════════════

def test_testovoe_pismo_cherez_exchange(admin_client, fake_smtp):
    _put(admin_client, notify_smtp_host="smtp.resort.local", notify_smtp_port="25",
         notify_smtp_security="none", notify_email_from="butler@resort.local",
         notify_email_reply_to="night@resort.local")
    r = admin_client.post("/api/notify/email/test", json={"to": "tech@resort.local, sec@resort.local; <tech@resort.local>"})
    assert r.status_code == 200, r.text
    assert r.json()["message_id"]
    assert len(fake_smtp) == 1
    sent = fake_smtp[0]
    assert sent["host"] == "smtp.resort.local" and sent["port"] == 25
    assert sent["security"] == "none"                       # релей без авторизации
    assert sent["from"] == "butler@resort.local"
    assert str(sent["to"]) == "tech@resort.local, sec@resort.local"
    assert "Тестовое письмо" in sent["subject"]
    assert "butler@resort.local" in sent["body"]


def test_test_email_reports_partial_smtp_rejection(admin_client, monkeypatch):
    class PartialSMTP:
        def __init__(self, host, port, *, timeout):
            pass

        def send_message(self, message):
            return {"wrong@resort.local": (550, b"Unknown address")}

        def quit(self):
            pass

    _put(admin_client, notify_smtp_host="smtp.resort.local", notify_smtp_port="25", notify_smtp_user="",
         notify_smtp_security="none", notify_email_from="butler@resort.local")
    monkeypatch.setattr("app.modules.notify.adapters.transports.email.smtplib.SMTP", PartialSMTP)
    response = admin_client.post("/api/notify/email/test",
                                 json={"to": "valid@resort.local, wrong@resort.local"})
    assert response.status_code == 502, response.text
    assert "часть получателей" in response.json()["detail"]


def test_pismo_bez_parametrov_ne_otpravlyaetsya(admin_client, fake_smtp):
    _put(admin_client, notify_smtp_host="", notify_email_from="")
    r = admin_client.post("/api/notify/email/test", json={"to": "tech@resort.local"})
    assert r.status_code == 502, r.text
    assert not fake_smtp

    _put(admin_client, notify_smtp_host="smtp.resort.local", notify_email_from="butler@resort.local")
    r = admin_client.post("/api/notify/email/test", json={"to": "не-адрес"})
    assert r.status_code == 400 and "адрес" in r.json()["detail"].lower(), r.text
    assert not fake_smtp


# ═══════════════════════════════ шаблоны ═══════════════════════════════

def test_shablony_svoy_u_kazhdogo_razdela(admin_client):
    tpls = admin_client.get("/api/notify/templates").json()["templates"]
    domains = {t["domain"] for t in tpls}
    assert domains == {"night", "cars"}, domains
    night = next(t for t in tpls if t["domain"] == "night")
    assert night["customized"] is False and "{items}" in night["text"]
    assert "{items}" in night["placeholders"] and "{car}" not in night["placeholders"]

    r = admin_client.put("/api/notify/templates/night", json={
        "text": "Служба {service}: найдено за смену {date}:\n{items}\nБатлеры: {duty}"})
    assert r.status_code == 200 and r.json()["customized"] is True, r.text
    saved = next(t for t in admin_client.get("/api/notify/templates").json()["templates"]
                 if t["domain"] == "night")
    assert saved["customized"] is True and "{duty}" in saved["text"]

    # предпросмотр подставляет образцовые значения — видно, что уйдёт получателю
    p = admin_client.post("/api/notify/templates/night/preview", json={"text": saved["text"]})
    assert p.status_code == 200, p.text
    text = p.json()["text"]
    assert "{service}" not in text and "Техническая служба" in text and "{items}" not in text

    # неизвестный плейсхолдер ловим при сохранении, а не после отправки
    r = admin_client.put("/api/notify/templates/night", json={"text": "Срок: {deadline}"})
    assert r.status_code == 400 and "{deadline}" in r.json()["detail"], r.text

    # возврат к тексту по умолчанию
    r = admin_client.put("/api/notify/templates/night", json={"text": night["default"]})
    assert r.status_code == 200 and r.json()["customized"] is False, r.text

    assert admin_client.put("/api/notify/templates/unknown", json={"text": "x"}).status_code == 404


# ══════════════════════ чистые функции слоя доставки ══════════════════════

def test_render_i_katalog_bez_seti():
    """Рендер шаблона, список недостатков и разбор Webhook — без сети и БД."""
    from app.modules.notify.adapters.transports.email import split_addresses
    from app.modules.notify.domain.templates import items_block, render_template

    assert render_template("{service}: {items}", {"service": "Техслужба", "items": ""}) \
        == "Техслужба: —"                       # пустое значение не оставляет дыру
    assert "{oops}" in render_template("{oops}", {})   # неизвестный плейсхолдер виден

    block = items_block([{"area": "Вилла 4001", "text": "Свет выключен", "comment": "мигает"},
                         {"area": "Лобби", "text": "Чистота пола", "comment": ""}])
    assert block.splitlines()[0] == "1. Вилла 4001 · Свет выключен — мигает"
    assert block.splitlines()[1] == "2. Лобби · Чистота пола"

    assert split_addresses("a@x.ru, b@x.ru; c@x.ru d@x.ru") == ["a@x.ru", "b@x.ru", "c@x.ru", "d@x.ru"]
    assert split_addresses("не-адрес") == []

    from app.modules.notify.domain.telegram import parse_update

    assert parse_update({"message": {"chat": {"id": "не-число"}}}) is None


def test_zakreplenie_chata_delaet_sluzhbu_gotovoy(admin_client):
    """Чаты берутся из общего каталога, закрепляются — в карточке службы."""
    svc = _service(admin_client, "Хозяйственная служба")
    assert svc["use_telegram"] is True and svc["ready_telegram"] is False
    r = admin_client.put(f"/api/night/services/{svc['id']}", json={
        **{k: svc[k] for k in ("name", "sort_order", "active", "use_telegram", "use_email",
                               "email_to", "email_copy", "note")},
        "chat_ids": [-1001234567890]})
    assert r.status_code == 200, r.text
    updated = r.json()["service"]
    assert updated["chat_ids"] == [-1001234567890] and updated["ready_telegram"] is True

    # каталог показывает, за кем закреплён чат
    chats = admin_client.get("/api/notify/chats").json()["chats"]
    row = next((c for c in chats if c["chat_id"] == -1001234567890), None)
    assert row is not None and "Хозяйственная служба" in row["used_by"]

    # возвращаем как было
    admin_client.put(f"/api/night/services/{svc['id']}", json={
        **{k: svc[k] for k in ("name", "sort_order", "active", "use_telegram", "use_email",
                               "email_to", "email_copy", "note")}, "chat_ids": []})


def test_otsutstvie_httpx_daet_ponyatnuyu_oshibku_ne_500(admin_client, monkeypatch):
    """Старое venv без httpx: 502 с инструкцией, а не «Internal Server Error».

    Регрессия боевого случая: экран «Чаты и Почта» падал в 500 на машинах, где
    окружение собрано без httpx.
    Транспорт обязан превращать отсутствие пакета в TransportError.
    """
    monkeypatch.setitem(sys.modules, "httpx", None)   # имитация неустановленного пакета
    r = admin_client.post("/api/notify/telegram/check", json={"token": TOKEN, "api": ""})
    assert r.status_code == 502, r.text
    detail = r.json()["detail"]
    assert "httpx" in detail and "uv sync" in detail
    assert put_config(admin_client,
                            json={"notify_telegram_token": TOKEN}).status_code == 200
    r = admin_client.post("/api/notify/telegram/test", json={"chat_id": -1})
    assert r.status_code == 502, r.text
    assert "httpx" in r.json()["detail"]


def test_httpx_obyavlen_v_obyazatelnyh_zavisimostyah():
    """Транспорт Telegram выходит в сеть из процесса: httpx — в основных зависимостях.

    Dev-группа в образ не ставится, поэтому обязательная для транспорта зависимость обязана
    быть в [project].dependencies файла pyproject.toml.
    """
    import re
    import tomllib

    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    names = {re.split(r"[<>=!~;\[]", d, maxsplit=1)[0].strip().lower() for d in project["project"]["dependencies"]}
    assert "httpx" in names


def test_manager_can_use_delivery_but_cannot_reconfigure(manager_role_client, monkeypatch, fake_telegram):
    from tests.factor_helpers import next_code

    client = manager_role_client
    before = _config(client)["config"]
    code = next_code("smirnov", monkeypatch)
    body = {"notify_timeout": "47", "code": code}
    assert client.put("/api/notify/config", json=body).status_code == 403
    assert client.put("/api/settings", json=[{"key": "notify_timeout", "value": "47"}]).status_code == 422
    assert _config(client)["config"] == before
    assert client.get("/api/notify/chats").status_code == 200
    templates = client.get("/api/notify/templates").json()["templates"]
    night = next(t for t in templates if t["domain"] == "night")
    assert client.put("/api/notify/templates/night", json={"text": night["text"]}).status_code == 200
    fake_telegram["queue"]["getMe"] = {"ok": True, "result": {"id": 77, "username": "bot"}}
    assert client.post("/api/notify/telegram/check", json={"token": TOKEN}).status_code == 200
    assert _config(client)["config"] == before


def test_notify_requires_fresh_factor_on_each_save(admin_client, monkeypatch):
    from tests.factor_helpers import next_code

    client = admin_client
    before = _config(client)["config"]
    body = {"notify_timeout": str(before["timeout"])}
    path = "/api/notify/config"
    code = next_code("admin", monkeypatch)
    for fields in ({}, {"code": None}, {"code": code, "unexpected": True}):
        assert client.put(path, json={**body, **fields}).status_code == 422
    wrong = str((int(code) + 1) % 1000000).zfill(6)
    assert client.put(path, json={"notify_timeout": "47", "code": wrong}).status_code == 401
    assert client.put(path, json={**body, "code": code}).status_code == 200
    assert client.put(path, json={"notify_timeout": "47", "code": code}).status_code == 401
    assert _config(client)["config"] == before
