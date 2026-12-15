"""Прикладной слой фонда (шаг 4е-1): статусы отказов задают классы, запись — одна транзакция,
предпросмотр ничего не сохраняет."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.audit import AuditLog
from app.core.errors import Conflict, Forbidden, NotFound, Validation
from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.application.catalog import FundVersion, UnitFlag
from app.modules.fund.application.fund import FundConflict, FundError, draft_store
from app.modules.fund.application.fund_xlsx import FileError
from app.modules.stays.application.blocks import BlockNotFound
from app.modules.stays.application.context import booking_resources
from app.modules.stays.application.coverage import CoverageForbidden
from app.modules.stays.application.mine import MineForbidden
from app.modules.stays.application.ooo import OooConflict, OooNotFound
from app.modules.stays.application.previewed import discarded
from app.modules.stays.application.reservations import ReservationConflict, ReservationInvalid
from tests.stays.helpers import API, FundDraft, uniq

from .test_fund_versions_api import _clean  # noqa: F401 — autouse: снять версии и сущности теста


def test_fund_draft_helper_publishes_changes_after_midnight(manager_role_client, today):
    today("2035-03-03")
    draft = FundDraft(manager_role_client)
    group = draft.call("POST", "groups", title="Корпус" + uniq())["id"]

    today("2035-03-04")
    draft.publish()

    snapshot = manager_role_client.get(f"{API}/fund/snapshot", params={"date": "2035-03-04"}).json()
    assert snapshot["version"]["valid_from"] == "2035-03-04"
    assert group in {row["id"] for row in snapshot["groups"]}


@pytest.mark.parametrize(("error", "status"), [
    (FundError, 422), (FundConflict, 409), (ReservationInvalid, 422), (ReservationConflict, 409),
    (CoverageForbidden, 403), (MineForbidden, 403), (OooNotFound, 404), (BlockNotFound, 404),
    (OooConflict, 409),
])
def test_status_is_a_property_of_the_error_class(error, status):
    assert error("текст").status_code == status


def test_fund_errors_are_service_errors():
    assert issubclass(FundError, Validation)
    assert issubclass(CoverageForbidden, FundError)
    assert not issubclass(FundConflict, Forbidden | NotFound)
    assert not issubclass(FundConflict, Conflict)       # статус 409 задан классом, а не родителем


def test_file_error_body_is_list_of_errors():
    body = fd.FundFileError([FileError("Объекты", 3, "нет вида"), FileError("", 0, "пустой файл")]).body
    assert body == {"errors": [{"sheet": "Объекты", "row": 3, "message": "нет вида"},
                               {"sheet": "", "row": 0, "message": "пустой файл"}]}


def test_discarded_rolls_back_everything_it_wrote(db):
    title = "апи-флаг-" + uniq()
    result = discarded(booking_resources(db), lambda: {"id": fd.save_flag(draft_store(db), {"title": title, "color": "#112233",
                                                            "sort_order": 1}, None)})
    assert result["id"]
    assert db.scalar(select(UnitFlag).where(UnitFlag.title == title)) is None


def test_flag_write_and_audit_are_one_transaction(admin_client, db, monkeypatch):
    """Сбой журнала откатывает и запись флага: «записалось всё или ничего»."""
    from app.modules.fund.adapters import drafts

    def broken(*_a, **_k):
        raise RuntimeError("журнал недоступен")
    monkeypatch.setattr(drafts, "audit", broken)
    title = "апи-флаг-" + uniq()
    with pytest.raises(RuntimeError):
        admin_client.post(f"{API}/fund/flags", json={"title": title, "color": "#112233"})
    db.rollback()
    assert db.scalar(select(UnitFlag).where(UnitFlag.title == title)) is None


def test_import_with_bad_file_leaves_no_draft_and_no_audit(admin_client, db):
    before = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) or 0
    r = admin_client.post(f"{API}/fund/import", data={"valid_from": "2091-01-01"},
                          files={"file": ("a.xlsx", b"not a workbook", "application/octet-stream")})
    assert r.status_code == 422
    assert set(r.json()) == {"errors"}
    assert r.json()["errors"][0].keys() == {"sheet", "row", "message"}
    db.rollback()
    assert fd.current_draft(draft_store(db)) is None
    assert db.scalar(select(AuditLog.id).where(AuditLog.id > before, AuditLog.action == "stays_fund_import")) is None


def test_preview_delete_keeps_draft_and_real_delete_removes_it(admin_client, db):
    opened = admin_client.post(f"{API}/fund/draft", json={"valid_from": "2092-01-01"}).json()
    r = admin_client.delete(f"{API}/fund/versions/{opened['id']}", params={"preview": 1, "rev": opened["rev"]})
    assert r.status_code == 200 and r.json()["preview"] is True and r.json()["overbook_refused"] is None
    db.rollback()
    assert db.get(FundVersion, opened["id"]) is not None
    r = admin_client.delete(f"{API}/fund/versions/{opened['id']}", params={"rev": opened["rev"]})
    assert r.status_code == 200 and r.json()["preview"] is False
    db.rollback()
    assert db.get(FundVersion, opened["id"]) is None


def test_draft_write_returns_new_rev_and_stale_rev_is_409(admin_client):
    d = admin_client.post(f"{API}/fund/draft", json={"valid_from": "2093-01-01"}).json()
    moved = admin_client.patch(f"{API}/fund/draft", json={"draft_id": d["id"], "rev": d["rev"], "valid_from": "2093-02-01"}).json()
    assert moved["rev"] == d["rev"] + 1
    stale = admin_client.patch(f"{API}/fund/draft", json={"draft_id": d["id"], "rev": d["rev"], "valid_from": "2093-03-01"})
    assert stale.status_code == 409
    admin_client.delete(f"{API}/fund/versions/{d['id']}", params={"rev": moved["rev"]})


def test_draft_move_and_revision_roll_back_on_audit_error(admin_client, db, monkeypatch):
    """Запись в журнал идёт после синхронизации строк, но до фиксации новой ревизии."""
    from app.modules.fund.adapters import drafts

    path = f"{API}/fund/draft"
    opened = admin_client.post(path, json={"valid_from": "2093-01-01"})
    assert opened.status_code == 200, opened.text
    draft = opened.json()
    move = {"draft_id": draft["id"], "rev": draft["rev"], "valid_from": "2093-02-01"}

    def unavailable(*args, **kwargs):
        raise RuntimeError("журнал недоступен")

    with monkeypatch.context() as patch:
        patch.setattr(drafts, "audit", unavailable)
        with pytest.raises(RuntimeError, match="журнал недоступен"):
            admin_client.patch(path, json=move)
    db.rollback()
    stored = db.get(FundVersion, draft["id"])
    assert stored.valid_from.isoformat() == draft["valid_from"]
    assert stored.rev == draft["rev"]
    retry = admin_client.patch(path, json=move)
    assert retry.status_code == 200, retry.text
    assert retry.json()["rev"] == draft["rev"] + 1
