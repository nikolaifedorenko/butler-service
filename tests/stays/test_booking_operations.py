"""Прикладной слой броней, блоков и OOO (шаг 4е-4): запись и аудит — одна транзакция,
предпросмотр ничего не сохраняет, отказы несут статус класса ошибки."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.errors import Validation
from app.modules.board.application import views
from app.modules.stays.adapters import availability as availability_store
from app.modules.stays.adapters import reservations as reservation_store
from app.modules.stays.adapters.orm import Block, Ooo, Reservation, StayGroup
from app.modules.stays.application.previewed import OverbookRefusedError

from .helpers import API, create_res, make_category, make_guest, res_body, uniq


def _broken_audit(module, monkeypatch) -> None:
    def broken(*_a, **_k):
        raise RuntimeError("журнал недоступен")
    monkeypatch.setattr(module, "audit", broken)


def test_view_error_is_a_validation_error():
    assert issubclass(views.ViewError, Validation) and issubclass(views.ViewError, ValueError)
    assert views.ViewError("текст").status_code == 422


def test_overbook_refusal_carries_preview_in_detail():
    e = OverbookRefusedError("нет объекта", {"moved": []})
    assert e.status_code == 409 and e.detail == {"message": "нет объекта", "overbook": True, "diff": {"moved": []}}


def test_group_is_not_saved_when_audit_fails(manager_client, db, monkeypatch):
    _broken_audit(reservation_store, monkeypatch)
    before = db.scalar(select(func.count()).select_from(StayGroup))
    with pytest.raises(RuntimeError):
        manager_client.post(f"{API}/groups", json={"title": "Откат"})
    db.rollback()
    assert db.scalar(select(func.count()).select_from(StayGroup)) == before


def test_reservation_is_not_saved_when_audit_fails(manager_client, manager_role_client, db, monkeypatch):
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client)
    number = "R" + uniq()
    _broken_audit(reservation_store, monkeypatch)
    body = res_body(cat, "2046-05-10", "2046-05-12", [(guest["id"], "main", None, None)], number=number)
    with pytest.raises(RuntimeError):
        manager_client.post(f"{API}/reservations", json=body)
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Reservation).where(Reservation.number == number)) == 0


def test_reservation_preview_saves_nothing(manager_client, manager_role_client, db):
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client)
    number = "R" + uniq()
    body = res_body(cat, "2046-06-10", "2046-06-12", [(guest["id"], "main", None, None)], number=number)
    r = manager_client.post(f"{API}/reservations", params={"preview": 1}, json=body)
    assert r.status_code == 200 and r.json()["preview"] is True and r.json()["overbook_refused"] is None
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Reservation).where(Reservation.number == number)) == 0


def test_reservation_update_requires_version_and_unknown_is_422(manager_client, manager_role_client):
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client)
    res = create_res(manager_client, cat, "2046-07-10", "2046-07-12", [(guest["id"], "main", None, None)])
    body = {k: res[k] for k in ("number", "check_in", "check_out", "category_id", "occupants")}
    assert manager_client.put(f"{API}/reservations/{res['id']}", json=body).status_code == 422
    stale = manager_client.put(f"{API}/reservations/{res['id']}", json={**body, "version": res["version"] + 9})
    assert stale.status_code == 409
    assert manager_client.put(f"{API}/reservations/99999999", json={**body, "version": 0}).status_code == 422
    assert manager_client.get(f"{API}/reservations/99999999").status_code == 404
    assert manager_client.get(f"{API}/reservations/99999999/cohabit").status_code == 404


def test_block_is_not_saved_when_audit_fails_and_preview_saves_nothing(manager_client, db, monkeypatch):
    title = "Блок" + uniq()
    body = {"title": title, "start": "2046-08-01", "end": "2046-08-03", "grid": {}}
    assert manager_client.post(f"{API}/blocks", params={"preview": 1}, json=body).status_code == 200
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Block).where(Block.title == title)) == 0
    _broken_audit(availability_store, monkeypatch)
    with pytest.raises(RuntimeError):
        manager_client.post(f"{API}/blocks", json=body)
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Block).where(Block.title == title)) == 0


def test_ooo_is_not_saved_when_audit_fails(manager_client, manager_role_client, db, monkeypatch):
    cat = make_category(manager_role_client, n_units=1)
    unit = cat["units"][0]["id"]
    _broken_audit(availability_store, monkeypatch)
    with pytest.raises(RuntimeError):
        manager_client.post(f"{API}/ooo", json={"unit_id": unit, "start": "2046-09-01", "end": "2046-09-03"})
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Ooo).where(Ooo.unit_id == unit)) == 0


@pytest.mark.parametrize("entry", ["blocks", "ooo"])
def test_availability_end_day_and_delete_preview(entry, manager_role_client, manager_client, db):
    """Дата выезда не занимает ночь блока, а утро окончания OOO входит в период."""
    from .test_preview import dump

    category = make_category(manager_role_client, n_units=2)
    marker = uniq()
    start, end = "2048-02-29", "2048-03-01"
    body = {"start": start, "end": end}
    if entry == "blocks":
        body.update(title=marker, grid={str(category["id"]): {start: 1}})
    else:
        body.update(reason=marker, unit_id=category["units"][0]["id"])
    path = f"{API}/{entry}"
    created = manager_client.post(path, json=body)
    assert created.status_code == 200, created.text
    row = created.json()["result"]

    def visible(day):
        response = manager_client.get(path, params={"first": day, "last": day, "q": marker})
        assert response.status_code == 200, response.text
        return row["id"] in {item["id"] for item in response.json()["rows"]}

    assert visible(start)
    assert visible(end) == (entry == "ooo")
    assert not visible("2048-03-02")
    before = dump(db)
    preview = manager_client.delete(f"{path}/{row['id']}", params={"version": row["version"], "preview": 1})
    assert preview.status_code == 200, preview.text
    assert preview.json()["result"] == {"id": row["id"], "deleted": True}
    assert dump(db) == before
    assert visible(start)
