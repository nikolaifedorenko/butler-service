"""Правка профиля сохраняет только переданные поля и проверяет исходную редакцию."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select

from app.core.audit import AuditLog

from .test_guests_api import API, _guest


def test_sparse_profile_update_preserves_omitted_fields(manager_client):
    guest = _guest(manager_client, phone="+79161234567", email="guest@example.test",
                   birth_date="1980-04-03", preferences={"food": "без глютена"},
                   special_dates=[{"date": "2026-10-24", "what": "годовщина"}], special=True,
                   note="До правки")
    path = f"{API}/guests/{guest['id']}"

    result = manager_client.put(path, json={"note": "Новая заметка"})

    assert result.status_code == 200, result.text
    stored = manager_client.get(path).json()
    assert stored["note"] == "Новая заметка"
    for key in ("last_name", "first_name", "phone", "email", "birth_date", "preferences", "special_dates", "special"):
        assert stored[key] == guest[key]


def test_explicit_empty_collections_and_null_date_clear_profile_fields(manager_client):
    guest = _guest(manager_client, birth_date="1980-04-03", preferences={"food": "без глютена"},
                   special_dates=[{"date": "2026-10-24", "what": "годовщина"}])
    path = f"{API}/guests/{guest['id']}"

    result = manager_client.put(path, json={"birth_date": None, "preferences": {}, "special_dates": []})

    assert result.status_code == 200, result.text
    assert result.json()["guest"]["birth_date"] is None
    assert result.json()["guest"]["preferences"] == {}
    assert result.json()["guest"]["special_dates"] == []
    assert manager_client.put(path, json={"last_name": None}).status_code == 422
    assert manager_client.put(path, json={"last_name": ""}).status_code == 422


def test_two_profile_updates_from_same_revision_can_only_save_once(admin_client, manager_client, db):
    guest = _guest(manager_client)
    path = f"{API}/guests/{guest['id']}"
    revision = guest.get("revision", "0" * 64)
    start = Barrier(2)

    def save(client, note):
        start.wait(timeout=10)
        return client.put(path, json={"last_name": guest["last_name"], "revision": revision, "note": note})

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(save, client, note) for client, note in (
            (admin_client, "Правка администратора"), (manager_client, "Правка менеджера"),
        )]
        results = [future.result() for future in futures]

    assert sorted(result.status_code for result in results) == [200, 409]
    saved = next(result.json()["guest"] for result in results if result.status_code == 200)
    conflict = next(result for result in results if result.status_code == 409)
    assert conflict.json()["detail"]["guest_revision"] is True
    current = manager_client.get(path).json()
    assert current["revision"] == saved["revision"] != revision
    assert current["note"] == saved["note"]
    assert db.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "stays_guest", AuditLog.target == f"guest:{guest['id']}",
    )) == 2  # создание и одна правка


def test_guest_preview_does_not_consume_revision(manager_client):
    guest = _guest(manager_client, note="До проверки")
    path = f"{API}/guests/{guest['id']}"
    revision = guest.get("revision", "0" * 64)
    payload = {"last_name": guest["last_name"], "note": "Предпросмотр", "revision": revision}

    preview = manager_client.put(path, params={"preview": 1}, json=payload)
    assert preview.status_code == 200, preview.text
    assert preview.json()["guest"]["note"] == "Предпросмотр"
    assert preview.json()["guest"]["revision"] == revision
    assert manager_client.get(path).json()["note"] == guest["note"]
    saved = manager_client.put(path, json=payload)
    assert saved.status_code == 200, saved.text
    assert saved.json()["guest"]["revision"] != revision
    assert manager_client.put(path, params={"preview": 1}, json=payload).status_code == 409


@pytest.mark.parametrize(("payload", "field"), [
    ({"note": "Не должна сохраниться", "email_address": "wrong@example.test"}, "email_address"),
    ({"special_dates": [{"date": "2026-06-01", "what": "Событие", "display": "wrong"}]}, "display"),
    ({"phone": None}, "phone"),
    ({"preferences": None}, "preferences"),
])
def test_invalid_guest_patch_changes_neither_profile_nor_audit(manager_client, db, payload, field):
    guest = _guest(manager_client, email="guest@example.test", note="До правки")
    path = f"{API}/guests/{guest['id']}"
    response = manager_client.put(path, json={**payload, "revision": guest["revision"]})

    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["loc"][-1] == field
    assert manager_client.get(path).json() == guest
    assert db.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "stays_guest", AuditLog.target == f"guest:{guest['id']}",
    )) == 1
