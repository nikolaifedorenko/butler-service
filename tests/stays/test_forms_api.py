"""Недостающие формы: совместное проживание одной операцией
с предпросмотром, подходящие брони, справочник фонда для батлера."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.modules.stays.adapters import reservations as reservation_store
from app.modules.stays.adapters.orm import Reservation, StayGroup

from .helpers import API, create_res, make_category, make_guest, units_of


def _get(c, rid):
    return c.get(f"{API}/reservations/{rid}").json()


def test_cohabit_candidates(manager_role_client, manager_client):
    cat = make_category(manager_role_client, n_units=3)
    a = create_res(manager_client, cat, "2039-01-02", "2039-01-06", [(make_guest(manager_client, "Сожитель")["id"], "main", None, None)])
    b = create_res(manager_client, cat, "2039-01-03", "2039-01-05")
    create_res(manager_client, cat, "2039-01-10", "2039-01-12")                 # не пересекается
    got = manager_client.get(f"{API}/reservations/{b['id']}/cohabit").json()
    assert [x["reservation_id"] for x in got] == [a["id"]]
    assert got[0]["main_guest"] == "Сожитель" and got[0]["group_id"] is None


def test_join_and_leave_group_with_preview(manager_role_client, manager_client):
    cat = make_category(manager_role_client, n_units=3)
    a = create_res(manager_client, cat, "2039-02-02", "2039-02-06")
    b = create_res(manager_client, cat, "2039-02-03", "2039-02-05")
    body = {"reservation_ids": [a["id"], b["id"]]}
    pv = manager_client.post(f"{API}/groups/join", params={"preview": 1}, json=body).json()
    assert _get(manager_client, a["id"])["group_id"] is None                  # предпросмотр ничего не сохранил
    sv = manager_client.post(f"{API}/groups/join", json=body)
    assert sv.status_code == 200 and sv.json()["diff"] == pv["diff"]
    ga, gb = _get(manager_client, a["id"]), _get(manager_client, b["id"])
    assert ga["group_id"] == gb["group_id"] is not None and units_of(ga) == units_of(gb)
    left = manager_client.post(f"{API}/groups/leave", json={"reservation_id": b["id"]})
    assert left.status_code == 200 and _get(manager_client, b["id"])["group_id"] is None


def test_join_group_requires_same_category(manager_role_client, manager_client):
    c1, c2 = make_category(manager_role_client), make_category(manager_role_client)
    a = create_res(manager_client, c1, "2039-03-02", "2039-03-06")
    b = create_res(manager_client, c2, "2039-03-02", "2039-03-06")
    r = manager_client.post(f"{API}/groups/join", json={"reservation_ids": [a["id"], b["id"]]})
    assert r.status_code == 422 and r.json()["detail"] == "Совместное проживание — брони одной категории"


def test_join_prefers_first_requested_group_and_inherits_its_moves(manager_role_client, manager_client):
    cat = make_category(manager_role_client, n_units=3)
    first, second = [manager_client.post(f"{API}/groups", json={"title": title}).json()["id"]
                     for title in ("Первая", "Вторая")]
    a = create_res(manager_client, cat, "2039-03-12", "2039-03-17", group_id=first)
    move = {"move_date": "2039-03-15", "category_id": cat["id"]}
    unit_id = cat["units"][0]["id"]
    b = create_res(manager_client, cat, "2039-03-12", "2039-03-17", group_id=second, moves=[move],
                   pins={"0": unit_id})
    before = _get(manager_client, b["id"])
    path = f"{API}/groups/join"
    single = manager_client.post(path, json={"reservation_ids": [b["id"], b["id"]]})
    assert single.status_code == 422
    missing = manager_client.post(path, json={"reservation_ids": [b["id"], 99999999]})
    assert missing.status_code == 422
    joined = manager_client.post(path, json={"reservation_ids": [b["id"], a["id"], b["id"]]})
    assert joined.status_code == 200, joined.text
    assert joined.json()["result"]["group_id"] == second
    assert _get(manager_client, a["id"])["moves"] == [move]
    assert _get(manager_client, a["id"])["group_id"] == second
    current = _get(manager_client, b["id"])
    assert current["version"] == before["version"]
    assert current["segments"][0]["pinned"] and current["segments"][0]["unit_id"] == unit_id


def test_join_rolls_back_new_group_and_both_bookings_when_audit_fails(
        manager_role_client, manager_client, db, monkeypatch):
    cat = make_category(manager_role_client)
    a, b = [create_res(manager_client, cat, "2039-05-12", "2039-05-15") for _ in range(2)]
    ids = [a["id"], b["id"]]
    before = [_get(manager_client, rid) for rid in ids]
    group_count = db.scalar(select(func.count()).select_from(StayGroup))

    def fail_audit(session, *_args, **_kwargs):
        group_ids = set(session.scalars(select(Reservation.group_id).where(Reservation.id.in_(ids))))
        assert len(group_ids) == 1 and None not in group_ids
        raise RuntimeError("журнал недоступен")

    with monkeypatch.context() as patch:
        patch.setattr(reservation_store, "audit", fail_audit)
        with pytest.raises(RuntimeError, match="журнал недоступен"):
            manager_client.post(f"{API}/groups/join", json={"reservation_ids": ids})
    assert [_get(manager_client, rid) for rid in ids] == before
    db.rollback()
    assert db.scalar(select(func.count()).select_from(StayGroup)) == group_count


def test_fund_readable_by_butler(butler_client):
    body = butler_client.get(f"{API}/fund").json()
    assert "fields" in body and body["staff"] is None
