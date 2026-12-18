"""Ночной отчёт v2 — этап 5: экран «Недостатки смены», ручная отправка, общий журнал.

Правила, которые здесь закреплены тестами:
  * в отчёт попадают «Не ОК» И «Не проверено» (отдельный блок);
  * отправка только вручную: всё скопом или выборочно;
  * отправка — право night.dispatch, по умолчанию у всех ролей;
  * отправленное помечается и повторно не уходит;
  * если недостаток исправили ПОСЛЕ отправки — ничего не отправляем (ни «исправлено»,
    ни отзыва);
  * каждая служба получает своё сообщение всем своим получателям (не объединяем);
  * журнал общий (notify_dispatches): раздел, получатель, канал, состав снимком,
    статус, ошибка, число попыток; неудачную доставку можно повторить.

Сеть подменяется: sender Telegram и SMTP-mailer — заглушки.
"""
from __future__ import annotations

import pytest

from tests.notify_factor import put_config


def test_background_delivery_retains_originating_request(
        employee_client, app_stack, open_shift, channels, fake_telegram, monkeypatch, caplog):
    import json

    from sqlalchemy import select

    from app.core.audit import AuditLog
    from app.modules.jobs.adapters.queue import SqlQueueStore, SqlWorkerSessions
    from app.modules.jobs.application import queue, runner
    from app.modules.night.application import night_notify
    from app.modules.notify.adapters.orm import NotifyDispatch
    from app.modules.notify.application.dispatch import run_outbox

    with open_shift() as rep:
        item_id = _report_item_ids(employee_client, rep, "Вилла 4003")[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "чувствительная заметка")
        request_id = "night-correlation-background"
        with monkeypatch.context() as deferred:
            deferred.setattr(night_notify, "run_outbox", lambda *args, **kwargs: [])
            response = employee_client.post(
                f"/api/night/reports/{rep.id}/dispatch",
                headers={"X-Request-ID": request_id},
                json={"mode": "selected", "item_ids": [item_id]},
            )
        assert response.status_code == 200, response.text
        queued, = response.json()["dispatches"]
        caplog.set_level("INFO", logger="uvicorn.error")
        sessions = app_stack["SessionLocal"]
        with sessions() as session:
            job_id = queue.enqueue(SqlQueueStore(session), "notify_outbox")
        runner.run_pending(SqlWorkerSessions(sessions), {"notify_outbox": lambda db, _: run_outbox(db, ids=[queued["id"]])})
        with sessions() as session:
            row = session.get(NotifyDispatch, queued["id"])
            audit = session.scalars(select(AuditLog).where(
                AuditLog.action == "night_dispatch", AuditLog.target == f"report:{rep.id}",
            ).order_by(AuditLog.id.desc())).first()
            assert audit is not None and getattr(audit, "request_id", None) == request_id
            assert row.status == "sent" and getattr(row, "request_id", None) == request_id
        events = [json.loads(entry.message) for entry in caplog.records if entry.message.startswith("{")]
        event, = [e for e in events if e.get("dispatch_id") == queued["id"]]
        assert event["event"] == "notification_finished"
        assert (event["request_id"], event["ref_id"], event["attempt"], event["status"]) == (
            request_id, rep.id, 1, "sent",
        )
        assert (event["job_id"], event["job_attempt"]) == (job_id, 1)
        assert "чувствительная заметка" not in caplog.text

TOKEN = "999:TEST-token-for-dispatch-tests"
CHAT_TECH = -100111222333
CHAT_SEC = -100444555666

SERVICE_FIELDS = ("name", "sort_order", "active", "use_telegram", "use_email",
                  "email_to", "email_copy", "note")


@pytest.fixture()
def fake_telegram(monkeypatch):
    calls: list[dict] = []
    state = {"fail": False}

    def sender(url, payload, files, timeout):
        method = url.rsplit("/", 1)[-1]
        # файл приходит открытым дескриптором (поток с диска) — читаем, как httpx
        files = {k: (n, f.read(), m) for k, (n, f, m) in (files or {}).items()} or files
        calls.append({"method": method, "payload": payload, "files": files})
        if state["fail"] is True or state["fail"] == method:
            return {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
        return {"ok": True, "result": {"message_id": 1000 + len(calls)}}

    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", sender)
    return {"calls": calls, "state": state}


@pytest.fixture()
def fake_smtp(monkeypatch):
    sent: list[dict] = []
    state = {"fail": False}

    def mailer(cfg, msg):
        if state["fail"]:
            from app.modules.notify.ports.transports import TransportError
            raise TransportError("Почтовый сервер недоступен: SMTPException")
        sent.append({"to": msg["To"], "cc": msg["Cc"], "subject": msg["Subject"],
                     "body": msg.get_content(), "message_id": msg["Message-ID"],
                     "attachments": len(list(msg.iter_attachments()))})

    monkeypatch.setattr("app.modules.notify.adapters.transports.email.smtp_mailer", mailer)
    return {"sent": sent, "state": state}


@pytest.fixture()
def channels(admin_client):
    """Транспорт настроен, у служб заполнены каналы; после теста — как было."""
    def _svc(name):
        rows = admin_client.get("/api/night/services").json()["services"]
        return next(s for s in rows if s["name"] == name)

    def _put(svc, **patch):
        body = {k: svc[k] for k in SERVICE_FIELDS}
        body["chat_ids"] = svc["chat_ids"]
        body.update(patch)
        r = admin_client.put(f"/api/night/services/{svc['id']}", json=body)
        assert r.status_code == 200, r.text
        return r.json()["service"]

    before = {n: _svc(n) for n in ("Техническая служба", "Хозяйственная служба", "Служба безопасности")}
    put_config(admin_client, json={
        "notify_telegram_token": TOKEN, "notify_smtp_host": "smtp.resort.local",
        "notify_smtp_port": "25", "notify_smtp_security": "none",
        "notify_email_from": "butler@resort.local"})
    _put(before["Техническая служба"], use_telegram=True, use_email=False,
         chat_ids=[CHAT_TECH], email_to="")
    _put(before["Хозяйственная служба"], use_telegram=False, use_email=True,
         chat_ids=[], email_to="hoz@resort.example", email_copy="night@resort.example")
    _put(before["Служба безопасности"], use_telegram=True, use_email=False,
         chat_ids=[CHAT_SEC], email_to="")
    yield {"tech": CHAT_TECH, "hoz": "hoz@resort.example", "sec": CHAT_SEC}
    for svc in before.values():
        _put(svc)
    put_config(admin_client, json={
        "notify_telegram_token": "clear", "notify_smtp_host": "", "notify_email_from": ""})


def _defects(client, rep) -> dict:
    r = client.get(f"/api/night/reports/{rep.id}/defects")
    assert r.status_code == 200, r.text
    return r.json()


def _items_of_service(client, rep, service_name: str, kind: str | None = None) -> list[dict]:
    d = _defects(client, rep)
    g = next((g for g in d["groups"] if g["service_name"] == service_name), None)
    rows = g["defects"] if g else []
    return [r for r in rows if kind is None or r["kind"] == kind]


def _answer(client, item_id: int, answer: str, comment: str = "") -> None:
    r = client.put(f"/api/night/items/{item_id}/answer",
                   json={"answer": answer, "comment": comment})
    assert r.status_code == 200, r.text


TECH_IDX = 1        # «Свет выключен» → Техническая служба
HOZ_IDX = 2         # «Вилла убрана» → Хозяйственная служба


def _report_item_ids(client, rep, area_name: str) -> list[dict]:
    r = client.get(f"/api/night/reports/{rep.id}")
    assert r.status_code == 200, r.text
    sec = next(s for s in r.json()["report"]["areas"] if s["name"] == area_name)
    return sec["items"]


# ═══════════════════════ состав отчёта о недостатках ═══════════════════════

def test_v_otchet_popadayut_ne_ok_i_ne_provereno(employee_client, open_shift):
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        _answer(employee_client, items[TECH_IDX]["id"], "bad", "Лампа мигает у входа")
        _answer(employee_client, items[0]["id"], "ok")

        d = _defects(employee_client, rep)
        kinds = {row["kind"] for row in d["items"]}
        assert kinds == {"bad", "unchecked"}, kinds
        bad = [row for row in d["items"] if row["kind"] == "bad"]
        assert len(bad) == 1 and bad[0]["comment"] == "Лампа мигает у входа"
        assert bad[0]["area"] == "Вилла 4003" and bad[0]["zone"] == "Семейные виллы"
        assert bad[0]["service_name"] == "Техническая служба"      # снимок службы из шаблона зоны
        assert d["counts"]["bad"] == 1 and d["counts"]["unchecked"] >= 1
        assert d["counts"]["total"] == d["counts"]["bad"] + d["counts"]["unchecked"] \
            + d["counts"]["fixed_after_dispatch"]
        # ночные батлеры смены — для плейсхолдера {duty}
        assert d["duty"] and d["duty"] != "—"
        assert d["template"]["text"] and "{items}" in d["template"]["text"]


def test_gruppy_po_sluzhbam_i_prichiny_otkaza(employee_client, open_shift):
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        _answer(employee_client, items[TECH_IDX]["id"], "bad", "не горит")
        d = _defects(employee_client, rep)
        names = [g["service_name"] for g in d["groups"]]
        assert "Техническая служба" in names
        tech = next(g for g in d["groups"] if g["service_name"] == "Техническая служба")
        assert tech["counts"]["sendable"] >= 1
        # чаты не закреплены → отправить нельзя, причина видна до отправки
        assert tech["ready"] is False
        assert any("чат" in p for p in tech["problems"]), tech["problems"]


# ═══════════════════════════════ отправка ═══════════════════════════════

def test_otpravka_vsey_smuny_vsem_sluzhbam(employee_client, admin_client, open_shift,
                                            channels, fake_telegram, fake_smtp):
    with open_shift() as rep:
        v4003 = _report_item_ids(employee_client, rep, "Вилла 4003")
        _answer(employee_client, v4003[TECH_IDX]["id"], "bad", "Свет не выключен в холле")
        _answer(employee_client, v4003[HOZ_IDX]["id"], "bad", "Уборка не завершена")

        tech_row = _defects(employee_client, rep)
        ids = [row["id"] for g in tech_row["groups"] for row in g["defects"]
               if row["kind"] == "bad" and row["sendable"]]
        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                 json={"mode": "selected", "item_ids": ids})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["sent"] == 2 and body["failed"] == 0, body      # чат технике + письмо хозяйственной
        assert body["marked"] == 2

        # чат — службе с каналом «чат», письмо — службе с каналом «письмо»
        tg = [c for c in fake_telegram["calls"] if c["method"] == "sendMessage"]
        assert any(c["payload"]["chat_id"] == channels["tech"] for c in tg)
        assert any("Свет не выключен в холле" in c["payload"]["text"] for c in tg)
        assert any("Ночные батлеры смены" in c["payload"]["text"] for c in tg)
        mail = fake_smtp["sent"]
        assert mail and channels["hoz"] in mail[0]["to"]
        assert "night@resort.example" in mail[0]["cc"]            # копия службы
        assert "Уборка не завершена" in mail[0]["body"]
        assert "Ночной отчёт" in mail[0]["subject"]

        # отправленное помечено и повторно не уходит
        d = _defects(employee_client, rep)
        assert d["counts"]["dispatched"] == 2
        sent_rows = [row for g in d["groups"] for row in g["defects"] if row["dispatched"]]
        assert len(sent_rows) == 2 and all(row["dispatched_at"] for row in sent_rows)
        assert all(not row["sendable"] for row in sent_rows)

        r2 = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                  json={"mode": "selected", "item_ids": ids})
        assert r2.status_code == 422 and "уже отправлено" in r2.json()["detail"], r2.text


def test_ne_otmechennoe_ukhodit_vmeste_so_vsem(employee_client, admin_client, open_shift,
                                               channels, fake_telegram, fake_smtp):
    """Решение владельца: «Не проверено» включается в отчёт отдельным блоком.

    Отправка «всё скопом» забирает и замечания, и неотмеченные пункты; службы без
    заполненного канала не получают ничего, но причины видны в ответе (skipped).
    """
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        _answer(employee_client, items[TECH_IDX]["id"], "bad", "не горит")
        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch", json={"mode": "all"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["marked"] >= 20, body["marked"]              # неотмеченные пункты тоже ушли
        tech = next(d for d in body["dispatches"] if d["recipient_name"] == "Техническая служба")
        kinds = {i["kind"] for i in tech["items"]}
        assert kinds == {"bad", "unchecked"}, kinds
        assert "Не проверено" not in tech["message"] and "не горит" in tech["message"]
        # у служб без канала отправки нет, но причина видна
        skipped = {s["service_name"]: s["problems"] for s in body["skipped"]}
        assert "Батлер-сервис" in skipped and any("чат" in p for p in skipped["Батлер-сервис"])


def test_vyborochnaya_otpravka_i_otpravka_sluzhbe(employee_client, admin_client, open_shift,
                                                  channels, fake_telegram, fake_smtp):
    with open_shift() as rep:
        # два замечания одной службе — в разных объектах зоны (в одном объекте
        # пункт «Свет выключен» всего один)
        for area, note in (("Вилла 4003", "первый"), ("Вилла 4004", "второй")):
            items = _report_item_ids(employee_client, rep, area)
            _answer(employee_client, items[TECH_IDX]["id"], "bad", note)
        tech = _items_of_service(employee_client, rep, "Техническая служба", "bad")
        assert len(tech) == 2, [t["text"] for t in tech]

        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                 json={"mode": "selected", "item_ids": [tech[0]["id"]]})
        assert r.status_code == 200, r.text
        assert r.json()["marked"] == 1
        texts = [c["payload"]["text"] for c in fake_telegram["calls"] if c["method"] == "sendMessage"]
        assert any("первый" in t for t in texts) and not any("второй" in t for t in texts)

        # вторая отправка — только оставшейся службе
        # отправка одной службе: только её позиции, и уже отправленное не дублируется
        rest = [t["id"] for t in _items_of_service(employee_client, rep, "Техническая служба", "bad")
                if t["sendable"]]
        r2 = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                  json={"mode": "selected", "item_ids": rest,
                                        "service_ids": [tech[0]["service_id"]]})
        assert r2.status_code == 200 and r2.json()["marked"] == 1, r2.text
        assert all(d["recipient_name"] == "Техническая служба" for d in r2.json()["dispatches"])


def test_ispravlennoe_posle_otpravki_bolshe_ne_ushlo(employee_client, admin_client, open_shift,
                                                     channels, fake_telegram, fake_smtp):
    with open_shift() as rep:
        v4003 = _report_item_ids(employee_client, rep, "Вилла 4003")
        item_id = v4003[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "не горит")
        assert employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                    json={"mode": "selected", "item_ids": [item_id]}).status_code == 200
        calls_before = len([c for c in fake_telegram["calls"] if c["method"] == "sendMessage"])

        # исправили после отправки: ничего не шлём и не отзываем
        _answer(employee_client, item_id, "ok")
        d = _defects(employee_client, rep)
        row = next((r for g in d["groups"] for r in g["defects"] if r["id"] == item_id), None)
        assert row is not None, "исправленная позиция пропала из отчёта"
        assert row["fixed_after_dispatch"] is True and row["sendable"] is False
        r2 = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                  json={"mode": "selected", "item_ids": [item_id]})
        assert r2.status_code == 422, r2.text
        assert len([c for c in fake_telegram["calls"] if c["method"] == "sendMessage"]) == calls_before


def test_bez_nastroennoy_dostavki_otpravka_409(employee_client, admin_client, open_shift):
    put_config(admin_client, json={
        "notify_telegram_token": "clear", "notify_smtp_host": "", "notify_email_from": ""})
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        _answer(employee_client, items[TECH_IDX]["id"], "bad", "не горит")
        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch", json={"mode": "all"})
        assert r.status_code == 409 and "Чаты и Почта" in r.json()["detail"], r.text


def test_predprosmotr_nichego_ne_otpravlyaet(employee_client, admin_client, open_shift,
                                             channels, fake_telegram, fake_smtp):
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        _answer(employee_client, items[TECH_IDX]["id"], "bad", "мигает лампа")
        r = employee_client.post(f"/api/night/reports/{rep.id}/defects/preview",
                                 json={"mode": "all"})
        assert r.status_code == 200, r.text
        msgs = r.json()["messages"]
        assert msgs and any("мигает лампа" in m["message"] for m in msgs)
        assert all("{items}" not in m["message"] for m in msgs)
        assert not fake_telegram["calls"] and not fake_smtp["sent"]
        assert _defects(employee_client, rep)["counts"]["dispatched"] == 0


def test_sboi_dostavki_vidny_v_zhurnale_i_povtoryayutsya(employee_client, admin_client,
                                                         open_shift, channels,
                                                         fake_telegram, fake_smtp):
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        _answer(employee_client, items[TECH_IDX]["id"], "bad", "не горит")
        fake_telegram["state"]["fail"] = True
        item_id = items[TECH_IDX]["id"]
        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                 json={"mode": "selected", "item_ids": [item_id]})
        assert r.status_code == 200, r.text
        assert r.json()["failed"] == 1 and r.json()["marked"] == 0     # не отправили — не помечаем

        journal = employee_client.get(f"/api/night/reports/{rep.id}/dispatches").json()["dispatches"]
        failed_rows = [row for row in journal if row["status"] == "failed"]
        # журнал общий и не редактируется: в нём могут быть строки прошлых отправок,
        # поэтому смотрим на свою попытку
        assert failed_rows and journal[0]["status"] == "failed"
        # ошибка транспорта в журнале — человекочитаемая (без токена и без сырого ответа)
        assert any("Чат не найден" in row["error"] for row in failed_rows), \
            [row["error"] for row in failed_rows]
        # позиция осталась неотправленной — можно повторить
        row = next(r for g in _defects(employee_client, rep)["groups"] for r in g["defects"]
                   if r["id"] == item_id)
        assert row["sendable"] is True and row["dispatched"] is False

        fake_telegram["state"]["fail"] = False
        retry = admin_client.post(f"/api/notify/dispatches/{failed_rows[0]['id']}/resend")
        assert retry.status_code == 200, retry.text
        row = retry.json()["dispatch"]
        assert row["status"] == "sent" and row["attempts"] == 2 and row["external_id"]

        # успешную доставку повторить нельзя
        assert admin_client.post(f"/api/notify/dispatches/{row['id']}/resend").status_code == 409


def test_obshchiy_zhurnal_dlya_razdelov(admin_client, employee_client, open_shift,
                                        channels, fake_telegram, fake_smtp):
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        item_id = items[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "не горит")
        assert employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                    json={"mode": "selected", "item_ids": [item_id]}).status_code == 200
        csv = admin_client.get("/api/notify/dispatches/export.csv?domain=night")
        assert csv.status_code == 200 and "night" in csv.text and "не горит" in csv.text, csv.text[:300]
        # журнал приложения — менеджменту; батлер видит журнал своей смены
        assert employee_client.get("/api/notify/dispatches/export.csv").status_code == 403
        assert employee_client.get(f"/api/night/reports/{rep.id}/dispatches").status_code == 200


def test_otpravit_mozhet_lyuboy_polzovatel_obhoda(employee_client, admin_client, open_shift,
                                                  channels, fake_telegram, fake_smtp):
    """night.dispatch по умолчанию у всех ролей: отправляет тот, кто ведёт обход (В-5)."""
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        item_id = items[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "не горит")
        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                 json={"mode": "selected", "item_ids": [item_id]})
        assert r.status_code == 200, r.text
        journal = employee_client.get(f"/api/night/reports/{rep.id}/dispatches").json()["dispatches"]
        assert journal and journal[0]["actor_name"]


def test_vlozheniya_uhodyat_vmeste_s_soobshcheniem(employee_client, admin_client, open_shift,
                                                  channels, fake_telegram, fake_smtp):
    """Фото и видео отметки прикрепляются к сообщению службы."""
    png = b"\x89PNG\r\n\x1a\n" + b"\x01" * 64
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        item_id = items[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "трещина на витраже")
        up = employee_client.post(f"/api/night/items/{item_id}/photo",
                                  files={"file": ("tresh.png", png, "image/png")})
        assert up.status_code == 200, up.text

        d = _defects(employee_client, rep)
        row = next(r for g in d["groups"] for r in g["defects"] if r["id"] == item_id)
        assert len(row["media"]) == 1 and row["media"][0]["media_type"] == "photo"

        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                 json={"mode": "selected", "item_ids": [item_id]})
        assert r.status_code == 200, r.text
        media_calls = [c for c in fake_telegram["calls"] if c["method"] == "sendPhoto"]
        assert media_calls and media_calls[0]["files"]["photo"][1] == png
        journal = employee_client.get(f"/api/night/reports/{rep.id}/dispatches").json()["dispatches"]
        tech_row = next(x for x in journal if x["recipient_name"] == "Техническая служба")
        assert tech_row["media_count"] == 1


def test_bez_prava_night_dispatch_otpravit_nelzya(employee_client, db, open_shift):
    """В-5: право снято индивидуально — отправка 403, а смотреть недостатки можно."""
    from sqlalchemy import select

    from app.core.identity import AccessGrant, User

    grant = AccessGrant(user_id=db.scalar(select(User.id).where(User.username == "ivanov")),
                        permission="night.dispatch", effect="deny")
    db.add(grant)
    db.commit()
    try:
        with open_shift() as rep:
            assert employee_client.get(f"/api/night/reports/{rep.id}/defects").status_code == 200
            r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch", json={"mode": "all"})
            assert r.status_code == 403, r.text
    finally:
        db.delete(grant)
        db.commit()


def test_parallelnaya_otpravka_poluchaet_409(employee_client, admin_client, open_shift,
                                              channels, fake_telegram, fake_smtp):
    """CONC-02: пока идёт одна отправка (замок взят), вторая — 409 и ничего не шлёт;
    после неё отправка проходит."""
    from app.core.startup_lock import try_lock

    with open_shift() as rep:
        item_id = _report_item_ids(employee_client, rep, "Вилла 4003")[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "не горит")
        body = {"mode": "selected", "item_ids": [item_id]}
        with try_lock("night-dispatch") as got:
            assert got
            r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch", json=body)
            assert r.status_code == 409, r.text
        assert not [c for c in fake_telegram["calls"] if c["method"] == "sendMessage"]
        r = employee_client.post(f"/api/night/reports/{rep.id}/dispatch", json=body)
        assert r.status_code == 200 and r.json()["sent"] == 1, r.text


def test_padenie_posle_ocheredi_ne_dubliruet(employee_client, admin_client, open_shift, db,
                                             channels, fake_telegram, fake_smtp, monkeypatch):
    """CONC-02 (outbox): процесс упал после постановки в очередь, до сети. Повторная
    отправка не находит неотправленного, фоновый отправщик доставляет ровно один раз."""
    from app.modules.night.application import night_notify
    from app.modules.notify.application.dispatch import run_outbox

    def crash(*args, **kwargs):
        raise RuntimeError("процесс упал до сети")

    with open_shift() as rep:
        item_id = _report_item_ids(employee_client, rep, "Вилла 4003")[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "не горит")
        body = {"mode": "selected", "item_ids": [item_id]}
        monkeypatch.setattr(night_notify, "run_outbox", crash)
        with pytest.raises(RuntimeError):
            employee_client.post(f"/api/night/reports/{rep.id}/dispatch", json=body)
        monkeypatch.setattr(night_notify, "run_outbox", run_outbox)

        again = employee_client.post(f"/api/night/reports/{rep.id}/dispatch", json=body)
        assert again.status_code == 422, again.text                # позиция уже в очереди
        sent = lambda: [c for c in fake_telegram["calls"] if c["method"] == "sendMessage"]  # noqa: E731
        assert not sent()
        run_outbox(db)          # фоновая доотправка (bootstrap/night_sync)
        run_outbox(db)
        assert len(sent()) == 1
        journal = employee_client.get(f"/api/night/reports/{rep.id}/dispatches").json()["dispatches"]
        assert journal[0]["status"] == "sent"


def test_partial_telegram_failure_stays_in_dispatch_journal(employee_client, admin_client, open_shift,
                                                            channels, fake_telegram):
    import csv
    import io

    png = b"\x89PNG\r\n\x1a\n" + b"\x01" * 64
    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        item_id = items[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "трещина на витраже")
        up = employee_client.post(f"/api/night/items/{item_id}/photo",
                                  files={"file": ("tresh.png", png, "image/png")})
        assert up.status_code == 200, up.text
        send_url = f"/api/night/reports/{rep.id}/dispatch"
        selected = {"mode": "selected", "item_ids": [item_id]}
        fake_telegram["state"]["fail"] = "sendPhoto"

        first = employee_client.post(send_url, json=selected)
        assert first.status_code == 200, first.text
        failed = first.json()["dispatches"][0]
        assert failed["status"] == "failed" and failed["can_retry"]
        assert failed["status_title"] == "частично отправлено"
        assert employee_client.post(f"/api/notify/dispatches/{failed['id']}/resend").status_code == 403
        export = admin_client.get("/api/notify/dispatches/export.csv?domain=night")
        assert export.status_code == 200
        rows = csv.DictReader(io.StringIO(export.content.decode("utf-8-sig")), delimiter=";")
        assert any("трещина на витраже" in row["Состав отправки"] and row["Статус"] == failed["status_title"]
                   for row in rows)
        assert first.json()["marked"] == 1
        assert employee_client.post(send_url, json=selected).status_code == 422

        fake_telegram["state"]["fail"] = False
        retry = admin_client.post(f"/api/notify/dispatches/{failed['id']}/resend")
        assert retry.status_code == 200, retry.text
        assert retry.json()["dispatch"]["status"] == "sent"
        assert [c["method"] for c in fake_telegram["calls"]] == ["sendMessage", "sendPhoto", "sendPhoto"]


@pytest.mark.parametrize("second_outcome, sendable", [
    ("rejected", True), ("sent", False), ("unknown", False), ("simultaneous", True),
])
def test_background_releases_only_groups_that_definitively_failed(
        employee_client, admin_client, app_stack, open_shift, channels, monkeypatch, second_outcome, sendable):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.modules.night.application import night_notify
    from app.modules.notify.application.dispatch import run_outbox
    from app.modules.notify.ports.transports import UnknownDelivery

    services = admin_client.get("/api/night/services").json()["services"]
    service = next(row for row in services if row["name"] == "Техническая служба")
    second_chat = -100785785785
    updated = admin_client.put(f"/api/night/services/{service['id']}", json={
        **{k: service[k] for k in SERVICE_FIELDS}, "chat_ids": [channels["tech"], second_chat]})
    assert updated.status_code == 200, updated.text
    calls = []
    barrier = Barrier(2) if second_outcome == "simultaneous" else None

    def telegram(url, payload, files, timeout):
        chat_id = payload["chat_id"]
        calls.append(chat_id)
        if barrier is not None:
            barrier.wait(timeout=10)
        if chat_id == second_chat and second_outcome == "sent":
            return {"ok": True, "result": {"message_id": 610}}
        if chat_id == second_chat and second_outcome == "unknown":
            raise UnknownDelivery("Разрыв соединения")
        return {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}

    monkeypatch.setattr("app.modules.notify.adapters.transports.telegram.http_sender", telegram)
    with open_shift() as rep:
        item_id = _report_item_ids(employee_client, rep, "Вилла 4003")[TECH_IDX]["id"]
        _answer(employee_client, item_id, "bad", "Проверка отложенной доставки")
        url = f"/api/night/reports/{rep.id}/dispatch"
        payload = {"mode": "selected", "item_ids": [item_id]}

        with monkeypatch.context() as stub:
            stub.setattr(night_notify, "run_outbox", lambda *args, **kwargs: [])
            first = employee_client.post(url, json=payload)
        assert first.status_code == 200 and first.json()["queued"] == 2, first.text
        group = {int(r["target"]): r["id"] for r in first.json()["dispatches"]}

        def deliver_background(row_id):
            with app_stack["SessionLocal"]() as db:
                run_outbox(db, ids=[row_id])

        if barrier is not None:
            with ThreadPoolExecutor(max_workers=2) as pool:
                deliveries = [pool.submit(deliver_background, row_id) for row_id in group.values()]
                for delivery in deliveries:
                    delivery.result(timeout=20)
            barrier = None
        else:
            deliver_background(group[channels["tech"]])
            assert employee_client.post(url, json=payload).status_code == 422
            deliver_background(group[second_chat])
        assert sorted(calls) == sorted([channels["tech"], second_chat])
        row = next(row for row in _defects(employee_client, rep)["items"] if row["id"] == item_id)
        assert row["sendable"] is sendable and row["dispatched"] is not sendable
        if sendable:
            with monkeypatch.context() as stub:
                stub.setattr(night_notify, "run_outbox", lambda *args, **kwargs: [])
                again = employee_client.post(url, json=payload)
            assert again.status_code == 200 and again.json()["queued"] == 2, again.text
            assert admin_client.post(f"/api/notify/dispatches/{group[channels['tech']]}/resend").status_code == 409
            with app_stack["SessionLocal"]() as db:
                run_outbox(db, ids=[row["id"] for row in again.json()["dispatches"]])


def test_partial_smtp_retries_only_refused_cc(employee_client, admin_client, open_shift, channels, monkeypatch):
    refused = "night@resort.example"
    services = admin_client.get("/api/night/services").json()["services"]
    service = next(row for row in services if row["name"] == "Хозяйственная служба")
    update = {k: service[k] for k in SERVICE_FIELDS}
    update.update(email_to=f"{channels['hoz']}; {channels['hoz']}",
                  email_copy=f"{channels['hoz']}, {refused}, {refused}", chat_ids=[])
    saved = admin_client.put(f"/api/night/services/{service['id']}", json=update)
    assert saved.status_code == 200, saved.text
    calls = []

    def mailer(config, msg):
        calls.append((str(msg["To"] or ""), str(msg["Cc"] or "")))
        if len(calls) == 1:
            return {refused: (550, b"Recipient rejected")}
        return {}

    monkeypatch.setattr("app.modules.notify.adapters.transports.email.smtp_mailer", mailer)
    with open_shift() as rep:
        item_id = _report_item_ids(employee_client, rep, "Вилла 4003")[HOZ_IDX]["id"]
        _answer(employee_client, item_id, "bad", "Проверка копии письма")
        groups = _defects(employee_client, rep)["groups"]
        group = next(g for g in groups if g["service_id"] == service["id"])
        assert group["email_to"] == [channels["hoz"]]
        assert group["email_copy"] == [refused]
        url = f"/api/night/reports/{rep.id}/dispatch"
        payload = {"mode": "selected", "item_ids": [item_id]}
        response = employee_client.post(url, json=payload)
        assert response.status_code == 200, response.text
        outcome = response.json()
        failed = outcome["dispatches"][0]
        assert outcome["failed"] == 1 and outcome["marked"] == 1, outcome
        assert failed["status_title"] == "частично отправлено" and refused in failed["error"]
        assert failed["target"] == channels["hoz"]
        assert failed["external_id"]
        assert employee_client.post(url, json=payload).status_code == 422
        retry = admin_client.post(f"/api/notify/dispatches/{failed['id']}/resend")
        assert retry.status_code == 200 and retry.json()["dispatch"]["status"] == "sent", retry.text
        assert calls == [(channels["hoz"], refused), ("", refused)]


def test_smtp_disconnect_with_uncertain_receipt_does_not_release_night_items(
        employee_client, admin_client, open_shift, channels, app_stack, monkeypatch):
    from smtplib import SMTPServerDisconnected

    from app.modules.notify.application.dispatch import run_outbox

    calls = []

    class DisconnectedSMTP:
        def __init__(self, host, port, *, timeout):
            pass

        def send_message(self, message):
            calls.append(str(message["To"]))
            raise SMTPServerDisconnected("Connection lost waiting for DATA response")

        def quit(self):
            pass

    monkeypatch.setattr("app.modules.notify.adapters.transports.email.smtplib.SMTP", DisconnectedSMTP)
    with open_shift() as rep:
        item_id = _report_item_ids(employee_client, rep, "Вилла 4003")[HOZ_IDX]["id"]
        _answer(employee_client, item_id, "bad", "Неизвестный исход после передачи письма")
        url = f"/api/night/reports/{rep.id}/dispatch"
        payload = {"mode": "selected", "item_ids": [item_id]}
        response = employee_client.post(url, json=payload)
        assert response.status_code == 200, response.text
        outcome = response.json()
        failed = outcome["dispatches"][0]
        assert outcome["failed"] == 1 and outcome["marked"] == 1
        assert failed["status_title"] == "итог неизвестен" and "прежде чем повторять" in failed["error"]
        with app_stack["SessionLocal"]() as db:
            assert not run_outbox(db, ids=[failed["id"]])
        assert employee_client.post(url, json=payload).status_code == 422
        assert calls == [channels["hoz"]]

        def refused(config, msg):
            return {address: (550, b"refused") for address in (channels["hoz"], "night@resort.example")}

        monkeypatch.setattr("app.modules.notify.adapters.transports.email.smtp_mailer", refused)
        retry = admin_client.post(f"/api/notify/dispatches/{failed['id']}/resend")
        assert retry.status_code == 200, retry.text
        assert employee_client.post(url, json=payload).status_code == 422
        result = retry.json()["dispatch"]
        assert result["status_title"] == "итог неизвестен"
        assert "Сервер не принял получателей" in result["error"]



def test_duplicate_chat_receives_once_per_service(employee_client, admin_client, open_shift, channels,
                                                  fake_telegram, fake_smtp):
    """Повтор ID в одной службе не размножает сообщения, общий чат у разных служб допустим."""
    services = admin_client.get("/api/night/services").json()["services"]
    common, other = channels["tech"], channels["sec"]
    for name, chats in [("Техническая служба", [common, other, common]), ("Хозяйственная служба", [common])]:
        svc = next(s for s in services if s["name"] == name)
        update = {k: svc[k] for k in SERVICE_FIELDS}
        update.update(use_telegram=True, use_email=False, chat_ids=chats)
        result = admin_client.put(f"/api/night/services/{svc['id']}", json=update)
        assert result.status_code == 200, result.text

    with open_shift() as rep:
        items = _report_item_ids(employee_client, rep, "Вилла 4003")
        ids = [items[i]["id"] for i in (TECH_IDX, HOZ_IDX)]
        for item_id in ids:
            _answer(employee_client, item_id, "bad", "Общий чат двух служб")
        groups = _defects(employee_client, rep)["groups"]
        tech = next(g for g in groups if g["service_name"] == "Техническая служба")
        result = employee_client.post(f"/api/night/reports/{rep.id}/dispatch",
                                      json={"mode": "selected", "item_ids": ids})
        assert result.status_code == 200, result.text
        response = result.json()
        deliveries = [(row["recipient_name"], int(row["target"])) for row in response["dispatches"]]
        assert sorted(deliveries) == sorted([
            ("Техническая служба", common), ("Техническая служба", other), ("Хозяйственная служба", common),
        ])
        assert tech["chat_ids"] == [common, other]
        assert response["sent"] == 3 and response["marked"] == 2
        assert sorted(call["payload"]["chat_id"] for call in fake_telegram["calls"]) == sorted([common, common, other])
        assert not fake_smtp["sent"]


def test_unavailable_group_skipped_without_blocking_others(
    db, employee_client, admin_client, open_shift, channels, fake_telegram, fake_smtp,
):
    from app.modules.notify.models import NotifyChat

    missing = NotifyChat(chat_id=-81504, available=True)
    db.add(missing)
    db.commit()
    try:
        services = admin_client.get("/api/night/services").json()["services"]
        svc = next(s for s in services if s["name"] == "Техническая служба")
        update = {k: svc[k] for k in SERVICE_FIELDS}
        update["chat_ids"] = [channels["tech"], -81504]
        response = admin_client.put(f"/api/night/services/{svc['id']}", json=update)
        assert response.json()["service"]["unavailable_chat_ids"] == []
        with open_shift() as rep:
            item = _report_item_ids(employee_client, rep, "Вилла 4003")[TECH_IDX]
            _answer(employee_client, item["id"], "bad", "Лампа")
            body = {"mode": "selected", "item_ids": [item["id"]]}
            base = f"/api/night/reports/{rep.id}"
            preview = employee_client.post(f"{base}/defects/preview", json=body).json()["messages"]
            assert preview[0]["unavailable_chat_ids"] == []
            # Telegram сообщил об удалении бота после предпросмотра.
            missing.available = False
            db.commit()
            preview_after = employee_client.post(f"{base}/defects/preview", json=body).json()["messages"]
            assert preview_after[0]["unavailable_chat_ids"] == [-81504] and not preview_after[0]["problems"]
            result = employee_client.post(f"{base}/dispatch", json=body).json()
            assert result["sent"] == 1 and result["failed"] == 0 and result["marked"] == 1
            assert result["skipped"] == [{
                "service_id": svc["id"], "service_name": svc["name"], "defects": 1,
                "problems": ["Пропущено недоступных групп Telegram: 1. Остальные получатели добавлены в очередь."],
            }]
            assert [call["payload"]["chat_id"] for call in fake_telegram["calls"]] == [channels["tech"]]
    finally:
        db.delete(missing)
        db.commit()
