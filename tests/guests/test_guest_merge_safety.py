"""Безопасность объединения дублей: полнота переноса связанных данных (задачи), атомарность
при сбое посередине и сериализация конкурентных операций с той же парой карточек."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func, select, text

from app.core.audit import AuditLog
from app.modules.guests.application import guests
from app.modules.guests.application.catalog import Guest, GuestLink, GuestPref
from app.modules.stays.adapters.orm import Occupant
from app.modules.stays.application import guest_merge
from app.modules.tasks.adapters.orm import Task
from tests.stays.helpers import API, create_res, make_category, make_guest, uniq

MERGE = f"{API}/guests/merge"


def _task(client, employee_client, source: dict) -> dict:
    owner = employee_client.get("/api/auth/me").json()["user"]["employee_id"]
    r = client.post("/api/tasks", json={"title": "Связанная задача " + uniq(), "assignee_id": owner,
                                        "due_at": "2099-12-30T12:30", "source": source})
    assert r.status_code == 200, r.text
    return r.json()


def test_merge_repoints_task_sources(manager_client, manager_role_client, employee_client, db):
    """Задачи, созданные из карточки дубля, переходят оставленному; источник «бронь» не трогается."""
    cat = make_category(manager_role_client, n_units=1)
    keep, drop = make_guest(manager_client), make_guest(manager_client)
    res = create_res(manager_client, cat, "2043-01-10", "2043-01-12", [(drop["id"], "main", None, None)])
    by_guest = _task(manager_client, employee_client, {"kind": "guest", "guest_id": drop["id"]})
    by_res = _task(manager_client, employee_client, {"kind": "reservation", "reservation_id": res["id"]})

    r = manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["moves"]["tasks"] == 1

    db.expire_all()
    assert db.scalar(select(Task.source_guest_id).where(Task.id == by_guest["id"])) == keep["id"]
    assert db.scalar(select(Task.source_reservation_id).where(Task.id == by_res["id"])) == res["id"]


def test_merge_preview_reports_tasks_without_saving(manager_client, employee_client, db):
    keep, drop = make_guest(manager_client), make_guest(manager_client)
    task = _task(manager_client, employee_client, {"kind": "guest", "guest_id": drop["id"]})
    r = manager_client.post(MERGE, params={"preview": 1}, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["moves"]["tasks"] == 1
    db.expire_all()
    assert db.scalar(select(Task.source_guest_id).where(Task.id == task["id"])) == drop["id"]


# Каждый внешний ключ на guests.id и обработчик в слиянии. Новый FK без обработчика — падение:
# иначе слияние молча потеряет или испортит связанные данные (как было с задачами, SET NULL).
HANDLED_GUEST_FKS = {
    ("guests_links", "guest_a_id"): "guests.plan_links + apply_links",
    ("guests_links", "guest_b_id"): "guests.plan_links + apply_links",
    ("guests_prefs", "guest_id"): "guests.merge_prefs",
    ("stays_occupants", "guest_id"): "guest_merge.merge_occupants",
    ("stays_coverage_guests", "guest_id"): "guest_merge.merge_coverage",
    ("tasks", "source_guest_id"): "guest_merge: перенос источников задач",
}


def test_every_guest_fk_is_handled_by_merge(db):
    rows = db.execute(text("""
        SELECT kcu.table_name, kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema
        JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public'
          AND ccu.table_name = 'guests' AND ccu.column_name = 'id'
    """)).all()
    found = {(table, column) for table, column in rows}
    unknown = found - set(HANDLED_GUEST_FKS)
    missing = set(HANDLED_GUEST_FKS) - found
    assert not unknown and not missing, (
        f"FK на guests.id вне слияния: {sorted(unknown)} — добавьте обработчик в merge_guests и реестр; "
        f"в реестре лишние: {sorted(missing)}")


def test_merge_failure_midway_leaves_both_cards_untouched(manager_client, manager_role_client, db, monkeypatch):
    """Сбой после первых записей (здесь — на слиянии профиля): транзакция откатывает всё —
    проживания, связи, пожелания, обе карточки и журнал остаются в исходном состоянии."""
    u = uniq()
    cat = make_category(manager_role_client, n_units=1)
    keep = make_guest(manager_client, last="Держать" + u)
    drop = make_guest(manager_client, last="Ронять" + u)
    friend = make_guest(manager_client, last="Друг" + u)
    r = manager_client.post(f"{API}/guests/{drop['id']}/links", json={"guest_id": friend["id"], "kind": "colleague"})
    assert r.status_code == 200, r.text
    res = create_res(manager_client, cat, "2043-02-10", "2043-02-12", [(drop["id"], "main", None, None)])
    db.add(GuestPref(guest_id=drop["id"], kind="flag", ref_id=1, priority=3))
    db.commit()

    def snapshot() -> tuple:
        return (
            sorted(db.scalars(select(Occupant.guest_id).where(Occupant.reservation_id == res["id"]))),
            sorted((ln.guest_a_id, ln.guest_b_id, ln.kind) for ln in db.scalars(select(GuestLink))),
            sorted((p.guest_id, p.kind, p.ref_id) for p in db.scalars(select(GuestPref))),
            db.get(Guest, keep["id"]).note,
            db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "stays_guest_merge")),
        )

    before = snapshot()

    def broken(*_a, **_k):
        raise RuntimeError("сбой записи профиля")

    monkeypatch.setattr(guests, "merge_profile", broken)
    with pytest.raises(RuntimeError, match="сбой записи профиля"):
        manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    db.rollback()
    db.expire_all()
    assert db.get(Guest, drop["id"]) is not None
    assert snapshot() == before


def test_merge_without_task_repoint_provider_fails_loudly(manager_client, db, monkeypatch):
    """Провайдер переноса задач не подключён (сборка без bootstrap): громкая ошибка и откат,
    а не молчаливая потеря источников задач."""
    keep, drop = make_guest(manager_client), make_guest(manager_client)
    monkeypatch.setattr(guest_merge, "_task_guest_repoint", None)
    with pytest.raises(RuntimeError, match="Перенос источников задач не подключён"):
        manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    db.rollback()
    db.expire_all()
    assert db.get(Guest, drop["id"]) is not None


def test_concurrent_merges_of_same_pair_serialize(admin_client, manager_client, db):
    """Два одновременных объединения одной пары: замок модуля пропускает одно, второе видит
    уже удалённый дубль и получает 422 — без 500 и без полуслитого состояния."""
    keep, drop = make_guest(manager_client), make_guest(manager_client)
    start = Barrier(2)

    def merge(client):
        start.wait(timeout=10)
        return client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(merge, client) for client in (admin_client, manager_client)]
        results = [future.result() for future in futures]

    assert sorted(r.status_code for r in results) == [200, 422]
    db.expire_all()
    assert db.get(Guest, keep["id"]) is not None
    assert db.get(Guest, drop["id"]) is None


def test_merge_concurrent_with_drop_update_serialize(admin_client, manager_client, db):
    """Правка профиля дубля параллельно со слиянием: обе операции под одним замком. Правка успела —
    слияние переносит уже новое значение; слияние успело — правка получает 422, а не 500."""
    r = manager_client.post(f"{API}/guests", json={"last_name": "Оставить" + uniq(), "note": ""})
    assert r.status_code == 200, r.text
    keep = r.json()
    drop = make_guest(manager_client)
    revision = manager_client.get(f"{API}/guests/{drop['id']}").json()["revision"]
    start = Barrier(2)

    def merge():
        start.wait(timeout=10)
        return manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})

    def update():
        start.wait(timeout=10)
        return admin_client.put(f"{API}/guests/{drop['id']}",
                                json={"note": "Параллельная правка", "revision": revision})

    with ThreadPoolExecutor(max_workers=2) as pool:
        merge_future, update_future = pool.submit(merge), pool.submit(update)
        merged, updated = merge_future.result(), update_future.result()

    assert merged.status_code == 200, merged.text
    assert updated.status_code in (200, 422)
    db.expire_all()
    assert db.get(Guest, drop["id"]) is None
    kept = db.get(Guest, keep["id"])
    assert kept.note == ("Параллельная правка" if updated.status_code == 200 else "")
