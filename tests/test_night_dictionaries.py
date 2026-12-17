"""Справочники ночного обхода — операции прикладного слоя (ADR-0013, раздел 4): правка и
запись аудита — одна транзакция; отказ посреди операции не оставляет следов."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func, select

from app.core import errors
from app.core.audit import AuditLog
from app.core.settings_store import Setting
from app.modules.night.adapters.dictionaries import SqlDictionaryStore
from app.modules.night.adapters.reports import SqlReportStore
from app.modules.night.application import dictionaries as dicts
from app.modules.night.application import shift
from app.modules.night.models import NightArea, NightReport, NightZone

NAME = "Проверка транзакции справочника"


@pytest.fixture()
def admin(db):
    from app.core.auth import Principal
    from app.core.identity import User

    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


@pytest.fixture()
def cleanup(db):
    yield
    db.rollback()
    for model in (NightArea, NightZone):
        for row in db.scalars(select(model).where(model.name.like(f"{NAME}%"))):
            db.delete(row)
    db.commit()


def _count(app_stack, model, *where) -> int:
    with app_stack["SessionLocal"]() as other:        # другая сессия видит только зафиксированное
        return other.scalar(select(func.count()).select_from(model).where(*where))


def test_operation_commits_change_together_with_audit(app_stack, db, admin, cleanup):
    audits = _count(app_stack, AuditLog, AuditLog.action == "night_zone_create")
    zone = dicts.create_zone(SqlDictionaryStore(db), admin, dicts.ZoneIn(name=NAME))
    assert _count(app_stack, NightZone, NightZone.id == zone["id"]) == 1
    assert _count(app_stack, AuditLog, AuditLog.action == "night_zone_create") == audits + 1


def test_failure_after_writes_leaves_nothing(app_stack, db, admin, cleanup, monkeypatch):
    """Аудит — последний шаг операции: если он не записался, не записано и изменение."""
    def broken_audit(*args, **kwargs):
        raise RuntimeError("журнал недоступен")

    monkeypatch.setattr(SqlDictionaryStore, "audit", broken_audit)
    with pytest.raises(RuntimeError):
        dicts.create_areas_bulk(SqlDictionaryStore(db), admin, dicts.AreaBulkIn(prefix=f"{NAME} ", start=1, count=3))
    assert _count(app_stack, NightArea, NightArea.name.like(f"{NAME}%")) == 0
    assert db.scalar(select(func.count()).select_from(NightArea).where(NightArea.name.like(f"{NAME}%"))) == 0


@pytest.mark.parametrize("call, error, text", [
    (lambda db, p: dicts.create_zone(SqlDictionaryStore(db), p, dicts.ZoneIn(name="  ")), errors.Rejected, "Введите название зоны"),
    (lambda db, p: dicts.update_zone(SqlDictionaryStore(db), p, 10**9, dicts.ZoneIn(name="x")), errors.NotFound, "Зона не найдена"),
    (lambda db, p: dicts.create_area(SqlDictionaryStore(db), p, dicts.AreaIn(name="x", zone_id=10**9)), errors.Rejected,
     "Зона обхода не найдена"),
    (lambda db, p: dicts.create_service(SqlDictionaryStore(db), p, dicts.ServiceIn(name=NAME)), errors.Rejected, "хотя бы один канал"),
    (lambda db, p: dicts.area_checklist(SqlDictionaryStore(db), 10**9), errors.NotFound, "Область не найдена"),
])
def test_refusal_is_typed_error(db, admin, call, error, text):
    with pytest.raises(error, match=text):
        call(db, admin)


def test_duplicate_zone_is_conflict(db, admin, cleanup):
    dicts.create_zone(SqlDictionaryStore(db), admin, dicts.ZoneIn(name=NAME))
    with pytest.raises(errors.Conflict) as exc:
        dicts.create_zone(SqlDictionaryStore(db), admin, dicts.ZoneIn(name=NAME))
    assert exc.value.status_code == 409


START_DATE = "/api/night/start-date"
START_KEY = "night_start_date"


def test_start_date_guest(client):
    assert client.get(START_DATE).status_code == 401
    assert client.put(START_DATE, json={"start_date": "2027-01-01"}).status_code == 401


def test_start_date_concurrent_change(admin_client, restore_start_date):
    old = admin_client.get(START_DATE).json()["start_date"]
    new = "2027-01-10" if old != "2027-01-10" else "2027-01-11"
    change = {"start_date": new, "expected_start_date": old}
    assert admin_client.put(START_DATE, json=change).status_code == 200
    stale = {**change, "start_date": "2027-01-05"}
    assert admin_client.put(START_DATE, json=stale).status_code == 409
    assert admin_client.get(START_DATE).json() == {"start_date": new}
    assert admin_client.put(START_DATE, json={**change, "expected_start_date": None}).status_code == 200


def test_start_date_access(admin_client, manager_client, employee_client, restore_start_date):
    assert "night.edit" in manager_client.get("/api/auth/me").json()["permissions"]
    employee = employee_client.get("/api/auth/me").json()["user"]
    assert admin_client.post("/api/auth/impersonate", json={"employee_id": employee["employee_id"]}).status_code == 200
    try:
        for client in (manager_client, employee_client, admin_client):
            assert client.get(START_DATE).status_code == 403
            assert client.put(START_DATE, json={"start_date": "2027-01-01"}).status_code == 403
    finally:
        admin_client.post("/api/auth/impersonate/stop")


def test_start_date_validation(admin_client, restore_start_date):
    before = admin_client.get(START_DATE).json()
    assert admin_client.put(START_DATE).status_code == 422
    for payload in ({}, {"start_date": "2027-01-01", "extra": True},
                    *({"start_date": value} for value in (
                        None, "", "2026-02-30", "2026-12-17T00:00:00", "20261217", 0, "0", "2027-1-1"))):
        assert admin_client.put(START_DATE, json=payload).status_code == 422, payload
    assert admin_client.get(START_DATE).json() == before


def test_start_date_audit_and_settings(admin_client, db, admin, restore_start_date):
    assert admin_client.put(START_DATE, json={"start_date": "2026-12-17"}).status_code == 200
    saved = admin_client.put(START_DATE, json={"start_date": "2027-01-01"})
    assert saved.json() == {"start_date": "2027-01-01"}
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "night_start_date_update").order_by(AuditLog.id.desc()))
    assert entry.actor_id == admin.user.id
    assert entry.payload == {"old": "2026-12-17", "new": "2027-01-01"}
    assert admin_client.put("/api/settings", json=[]).status_code == 200
    override = [{"key": START_KEY, "value": "2026-12-18"}]
    assert admin_client.put("/api/settings", json=override).status_code == 422
    assert admin_client.get(START_DATE).json() == saved.json()


def test_start_date_before_sync_is_read_only(admin_client, db, open_shift, restore_start_date):
    with open_shift():
        if row := db.get(Setting, START_KEY):
            db.delete(row)
            db.commit()
        earliest = db.scalar(select(func.min(NightReport.date)))
        assert admin_client.get(START_DATE).json() == {"start_date": earliest.isoformat()}
        assert db.get(Setting, START_KEY) is None


def test_start_date_pending_and_existing(admin_client, employee_client, open_shift, monkeypatch, restore_start_date):
    monkeypatch.setattr(shift, "current_shift_date", lambda: dt.date(2099, 12, 31))
    with open_shift() as rep:
        assert admin_client.put(START_DATE, json={"start_date": "2100-01-01"}).status_code == 200
        pending = employee_client.get("/api/night/today").json()
        assert pending["available"] is False
        assert "01.01.2100" in pending["note"]
        monkeypatch.setattr(shift, "current_shift_date", lambda: rep.date)
        assert employee_client.get("/api/night/today").json()["report"]["id"] == rep.id


def test_start_date_failed_audit_rolls_back(admin_client, db, admin, monkeypatch, restore_start_date):
    admin.gate_permissions.add("night.start_date")
    before = {"start_date": "2026-12-17"}
    assert admin_client.put(START_DATE, json=before).status_code == 200

    def broken_audit(*args, **kwargs):
        raise RuntimeError("журнал недоступен")

    monkeypatch.setattr(SqlReportStore, "audit", broken_audit)
    with pytest.raises(RuntimeError, match="журнал недоступен"):
        shift.change_start_date(db, admin, dt.date(2027, 1, 1))
    assert admin_client.get(START_DATE).json() == before


def test_start_date_requires_permission_in_application(db, admin):
    admin.gate_permissions.add("night.edit")
    with pytest.raises(errors.Forbidden):
        shift.read_start_date(db, admin)
    with pytest.raises(errors.Forbidden):
        shift.change_start_date(db, admin, dt.date(2027, 1, 1))
