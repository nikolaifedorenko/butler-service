"""Карточку брони можно читать параллельно с редактированием."""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest


def test_opening_an_editor_requires_a_login_session():
    from sqlalchemy.orm import Session

    from app.core.auth import Principal
    from app.core.errors import Unauthorized
    from app.core.identity import User
    from app.modules.stays.adapters.edit_lease import SqlEditLeaseStore
    from app.modules.stays.application import edit_lease

    principal = Principal(User(username="editor"), None)
    with Session() as db, pytest.raises(Unauthorized, match="Войдите"):
        edit_lease.reserve(SqlEditLeaseStore(db), principal, reservation_id=15, group_id=None)


def test_one_editor_with_parallel_readers_and_atomic_save(demo_small, admin_client, manager_role_client):
    rid = demo_small.res[0]["id"]
    path = f"/api/stays/reservations/{rid}"
    lease = path + "/edit-lease"
    response = admin_client.post(lease)
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    assert manager_role_client.get(lease).json()["editor"]
    assert manager_role_client.get(path + "/card").status_code == 200
    assert manager_role_client.post(lease).status_code == 409
    assert admin_client.post(lease).status_code == 409    # вторая вкладка той же сессии

    doc = admin_client.get(path).json()
    change = {**doc, "note": "Единственная правка"}
    assert manager_role_client.put(path, json=change).status_code == 409
    assert manager_role_client.put(path, json={**change, "edit_token": token}).status_code == 409
    assert manager_role_client.post(path + "/status", json={"status": "cancelled", "version": doc["version"]}).status_code == 409

    decision = admin_client.put(path + "?preview=1", json={**change, "edit_token": token})
    assert decision.status_code == 200, decision.text
    assert manager_role_client.post(lease).status_code == 409
    saved = admin_client.put(path, json={**change, "edit_token": token})
    assert saved.status_code == 200, saved.text
    assert manager_role_client.get(path).json()["note"] == change["note"]
    second = manager_role_client.post(lease)
    assert second.status_code == 200, second.text
    second_token = second.json()["token"]
    assert second_token != token
    assert admin_client.put(path, json={**change, "edit_token": token}).status_code == 409
    assert manager_role_client.request("DELETE", lease, json={"token": second_token}).status_code == 200
    assert manager_role_client.request("DELETE", lease, json={"token": second_token}).status_code == 200
    assert admin_client.get(lease).json()["editor"] is None


def test_failed_save_rolls_back_the_reservation_and_retains_the_lease(
        demo_small, admin_client, manager_role_client, monkeypatch):
    from app.core.errors import Validation
    from app.modules.stays.application import reservation_edit

    rid = demo_small.res[0]["id"]
    path = f"/api/stays/reservations/{rid}"
    lease = path + "/edit-lease"
    token = admin_client.post(lease).json()["token"]
    before = admin_client.get(path).json()
    changed = {**before, "note": "Правка должна откатиться", "edit_token": token}

    def fail_after_removing_the_lease(*_args):
        raise Validation("Сбой при подготовке результата")

    with monkeypatch.context() as patch:
        patch.setattr(reservation_edit, "_result", fail_after_removing_the_lease)
        failed = admin_client.put(path, json=changed)
    assert failed.status_code == 422, failed.text
    assert manager_role_client.get(path).json() == before
    assert manager_role_client.post(lease).status_code == 409
    assert admin_client.put(path, json=changed).status_code == 200
    assert manager_role_client.get(lease).json()["editor"] is None


def test_expired_editor_cannot_save_and_late_release_cannot_remove_successor(
        demo_small, admin_client, manager_role_client, monkeypatch):
    from app.modules.stays.application import edit_lease

    rid = demo_small.res[0]["id"]
    path = f"/api/stays/reservations/{rid}"
    lease = path + "/edit-lease"
    instant = dt.datetime.now(dt.UTC)
    monkeypatch.setattr(edit_lease, "now", lambda: instant)
    token = admin_client.post(lease).json()["token"]
    instant += dt.timedelta(seconds=30)
    assert admin_client.put(lease, json={"token": token}).status_code == 200
    instant += dt.timedelta(seconds=100)
    assert manager_role_client.post(lease).status_code == 409  # новое время действует
    instant += dt.timedelta(seconds=20)  # точная граница после продления
    assert admin_client.put(lease, json={"token": token}).status_code == 409
    old = admin_client.get(path).json()
    assert admin_client.put(path, json={**old, "edit_token": token}).status_code == 409
    replacement = manager_role_client.post(lease)
    assert replacement.status_code == 200, replacement.text
    assert admin_client.request("DELETE", lease, json={"token": token}).status_code == 200
    assert admin_client.post(lease).status_code == 409


def test_replacement_lease_gets_full_term_after_waiting_for_the_row_lock(
        demo_small, admin_client, manager_role_client, monkeypatch):
    from sqlalchemy import event

    from app.core.db import engine
    from app.modules.stays.application import edit_lease

    rid = demo_small.res[0]["id"]
    path = f"/api/stays/reservations/{rid}/edit-lease"
    instant = dt.datetime(2026, 11, 29, 9, tzinfo=dt.UTC)
    monkeypatch.setattr(edit_lease, "now", lambda: instant)
    assert admin_client.post(path).status_code == 200
    instant += dt.timedelta(minutes=2)

    def advance_time_after_lock(_connection, _cursor, sql, _params, _context, _many):
        nonlocal instant
        if "stays_reservation_edit_leases" in sql and "FOR UPDATE" in sql:
            instant += dt.timedelta(seconds=30)

    event.listen(engine, "after_cursor_execute", advance_time_after_lock)
    try:
        response = manager_role_client.post(path)
    finally:
        event.remove(engine, "after_cursor_execute", advance_time_after_lock)
    assert response.status_code == 200, response.text
    instant = dt.datetime(2026, 11, 29, 9, 4, 29, tzinfo=dt.UTC)
    assert admin_client.get(path).json()["editor"]
    instant += dt.timedelta(seconds=1)
    assert admin_client.get(path).json()["editor"] is None


def test_simultaneous_claims_and_shared_stay(demo_small, admin_client, manager_role_client):
    first, second = demo_small.res[1:3]
    paths = [f"/api/stays/reservations/{entry['id']}/edit-lease" for entry in (first, second)]
    starting = Barrier(2)

    def claim(client, path):
        starting.wait(timeout=10)
        return client.post(path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_claim = pool.submit(claim, admin_client, paths[0])
        second_claim = pool.submit(claim, manager_role_client, paths[1])
        responses = [first_claim.result(), second_claim.result()]
    assert sorted(response.status_code for response in responses) == [200, 409]


def test_group_pin_invalidates_older_member_document(demo_small, admin_client, manager_role_client):
    first, second = demo_small.res[1:3]
    api = "/api/stays/reservations"
    stale = manager_role_client.get(f"{api}/{second['id']}").json()
    path = f"{api}/{first['id']}"
    token = admin_client.post(path + "/edit-lease").json()["token"]
    current = admin_client.get(path).json()
    assert manager_role_client.post(api, json={**current, "number": "New group member"}).status_code == 409
    unit_id = demo_small.cat["units"][1]["id"]
    saved = admin_client.put(path, json={**current, "pins": {"0": unit_id}, "edit_token": token})
    assert saved.status_code == 200, saved.text

    stale_save = manager_role_client.put(f"{api}/{second['id']}", json={**stale, "pins": {"0": None}})
    assert stale_save.status_code == 409, stale_save.text
    retained = manager_role_client.get(f"{api}/{second['id']}").json()
    assert retained["segments"][0]["unit_id"] == unit_id
    assert retained["segments"][0]["pinned"]
