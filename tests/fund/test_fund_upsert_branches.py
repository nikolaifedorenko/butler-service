"""Общая запись справочников в сессии вызывающей операции."""
from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.bootstrap import registry
from app.core.audit import AuditLog
from app.core.identity import User
from app.core.principal import Principal
from app.modules.fund.application.fund import FundError, StaleFundDraft, changes, draft_store
from app.modules.guests.application.guests import guest_dictionaries
from app.modules.stays.application.context import allocation_store, booking_resources, catalog_store
from app.modules.stays.application.previewed import discarded
from app.modules.stays.interface import _ops


def test_booking_ports_share_request_session():
    registry.wire()
    with Session() as db:
        for adapter in (_ops.duty(db), _ops.leases(db), _ops.groups(db), _ops.roster(db),
                        booking_resources(db).store, allocation_store(db), catalog_store(db),
                        guest_dictionaries(db), draft_store(db)):
            assert adapter.db is db


@pytest.mark.parametrize(("factory", "method", "missing"), [
    (guest_dictionaries, "save_field", "Поле не найдено"),
    (catalog_store, "save_label", "Метка не найдена"),
])
def test_dictionary_edit_preserves_id_and_snapshot(factory, method, missing, monkeypatch):
    registry.wire()
    with Session() as db:
        save = getattr(factory(db), method)
        columns = ("id", "title")
        monkeypatch.setattr(db, "flush", lambda: None)
        row, before = save(None, {"id": 17, "title": "A", "unknown": True}, columns)
        assert row in db.new and before == {}
        assert row.id is None and row.title == "A" and not hasattr(row, "unknown")
        row.id = 7
        monkeypatch.setattr(db, "get", lambda model, rid: row if rid == 7 else None)
        changed, before = save(7, {"id": 17, "title": "B"}, columns)
        assert changed.id == 7 and changed.title == "B"
        assert before == {"id": 7, "title": "A"}
        with pytest.raises(FundError, match=missing):
            save(8, {}, columns)


def test_preview_rolls_back_dictionary_and_audit_together(monkeypatch):
    registry.wire()
    with Session() as db:
        resources = booking_resources(db)
        monkeypatch.setattr(db, "flush", lambda: None)

        def change():
            row, _ = catalog_store(db).save_label(None, {"title": "A"}, ("title",))
            principal = Principal(User(id=42, username="editor"), None)
            resources.store.audit(principal, "preview", "label", changes({}, {"title": row.title}))
            assert row in db.new
            entry, = [item for item in db.new if isinstance(item, AuditLog)]
            assert (entry.actor_id, entry.payload) == (42, {"title": [None, "A"]})
            return row.title

        assert discarded(resources, change) == "A"
        assert not db.new and not db.in_transaction()


def test_stale_draft_returns_machine_readable_conflict():
    error = StaleFundDraft()
    assert error.status_code == 409
    assert error.detail == {"message": error.message, "code": "stale_fund_draft"}


def test_missing_dictionary_row_in_database(db):
    with pytest.raises(FundError, match="Метка не найдена"):
        catalog_store(db).save_label(10**9, {"title": "X"}, ("title",))
