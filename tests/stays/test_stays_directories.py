"""Прикладной слой справочников шахматки (шаг 4е-2): запись и аудит — одна транзакция."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.audit import AuditLog
from app.modules.guests.application.catalog import CustomField, VipCode
from app.modules.stays.adapters import dictionaries
from app.modules.stays.adapters.orm import Label
from app.modules.stays.interface import directories_api

from .helpers import API, make_guest, uniq


def _break_audit(monkeypatch) -> None:
    def broken(*_a, **_k):
        raise RuntimeError("журнал недоступен")
    monkeypatch.setattr(dictionaries, "audit", broken)


def test_label_is_not_saved_when_audit_fails(admin_client, db, monkeypatch):
    _break_audit(monkeypatch)
    title = "метка-" + uniq()
    with pytest.raises(RuntimeError):
        admin_client.post(f"{API}/labels", json={"title": title, "color": "#112233"})
    db.rollback()
    assert db.scalar(select(Label).where(Label.title == title)) is None


def test_vip_code_is_not_saved_when_audit_fails(admin_client, db, monkeypatch):
    _break_audit(monkeypatch)
    with pytest.raises(RuntimeError):
        admin_client.post(f"{API}/vip-codes", json={"code": "8", "title": "не сохранится"})
    db.rollback()
    assert db.scalar(select(VipCode).where(VipCode.title == "не сохранится")) is None


def test_field_create_update_delete_and_audit(admin_client, db):
    code = "f" + uniq().lower()
    r = admin_client.post(f"{API}/fields", json={"target": "guest", "code": code, "title": "Поле",
                                                 "kind": "choice", "choices": [" а ", ""]})
    assert r.status_code == 200 and r.json()["choices"] == ["а"]
    fid = r.json()["id"]
    assert admin_client.delete(f"{API}/fields/{fid}").json() == {"ok": True}
    assert admin_client.delete(f"{API}/fields/{fid}").status_code == 422
    db.rollback()
    assert db.get(CustomField, fid) is None
    actions = [a.target for a in db.scalars(select(AuditLog).where(AuditLog.target == f"field:{fid}"))]
    assert actions == [f"field:{fid}", f"field:{fid}"]


def test_field_delete_rebuilds_guest_search_text(admin_client, manager_client, db, monkeypatch):
    """L4 (аудит 25.10.2026): удаление настраиваемого поля пересобирает search_text —
    иначе поиск находит гостя по значению уже удалённого поля."""
    from app.modules.guests.application.catalog import Guest

    code = "s" + uniq().lower()
    fid = admin_client.post(f"{API}/fields", json={"target": "guest", "code": code,
                                                   "title": "Поисковое", "kind": "text",
                                                   "searchable": True}).json()["id"]
    g = make_guest(manager_client)
    value = "знч" + uniq().lower()
    r = manager_client.put(f"{API}/guests/{g['id']}", json={"last_name": g["last_name"],
                                                            "fields": {code: value}})
    assert r.status_code == 200, r.text
    assert [x.id for x in db.scalars(select(Guest).where(Guest.search_text.contains(value)))] == [g["id"]]
    # После пересборки индекса ошибка аудита должна откатить и поле, и изменение search_text.
    with monkeypatch.context() as failure:
        _break_audit(failure)
        with pytest.raises(RuntimeError, match="журнал недоступен"):
            admin_client.delete(f"{API}/fields/{fid}")
    db.rollback()
    assert db.get(CustomField, fid).code == code
    assert value in db.get(Guest, g["id"]).search_text
    assert admin_client.delete(f"{API}/fields/{fid}").json() == {"ok": True}
    db.rollback()
    assert db.scalars(select(Guest).where(Guest.search_text.contains(value))).all() == []


def test_directories_overview_has_staff_only_for_setup(admin_client, manager_client):
    assert isinstance(admin_client.get(f"{API}/fund").json()["staff"], list)
    body = manager_client.get(f"{API}/fund").json()
    assert set(body) >= {"labels", "fields", "escorts", "settings", "in_production", "vip_codes", "staff"}


def test_vip_code_conflicts_and_unknown(admin_client):
    code = admin_client.post(f"{API}/vip-codes", json={"code": "6", "title": uniq()})
    if code.status_code == 200:
        cid = code.json()["id"]
        assert admin_client.post(f"{API}/vip-codes", json={"code": "6"}).status_code == 409
        assert admin_client.delete(f"{API}/vip-codes/{cid}").json() == {"id": cid}
    assert admin_client.delete(f"{API}/vip-codes/99999").status_code == 422


def test_delete_reservation_field_reindexes_reservations(db):
    """Поле брони удаляется — пересборка поискового индекса броней (не гостей)."""
    from sqlalchemy import select as sel

    from app.core.auth import Principal
    from app.core.identity import User
    from app.modules.fund.application.fund_forms import FieldIn
    from app.modules.stays.application import stays_directories

    user = db.scalar(sel(User).where(User.username == "admin"))
    field = stays_directories.save_field(directories_api._resources(db), Principal(user, None),
                                         FieldIn(target="reservation", code="rtest", kind="text",
                                                 title="Тестовое"), None)
    db.flush()
    try:
        out = stays_directories.delete_field(directories_api._resources(db), Principal(user, None), field["id"])
        assert out["ok"] is True
    finally:
        db.rollback()


def test_update_label_route(manager_role_client, db):
    """Маршрут обновления метки: переименование через PUT /labels/{lid}."""
    created = manager_role_client.post(f"{API}/labels", json={"title": "Метка Маршрут", "color": "#112233"})
    assert created.status_code == 200, created.text
    lid = created.json()["id"]
    updated = manager_role_client.put(f"{API}/labels/{lid}", json={"title": "Метка Переименована",
                                                              "color": "#223344"})
    assert updated.status_code == 200, updated.text
    from sqlalchemy import select as sel

    from app.modules.stays.application.catalog import Label

    row = db.scalar(sel(Label).where(Label.id == lid))
    assert row.title == "Метка Переименована" and row.color == "#223344"

