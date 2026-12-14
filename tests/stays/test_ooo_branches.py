"""Ветви OOO (stays/application/ooo.py): инвертированный интервал (защита ядра),
слишком длинный интервал, «не найдено» при правке и удалении, отказы параметров
списка (период/направление/лимиты), пустой фонд пропускает строки, авторы из
пользователей."""
from __future__ import annotations

import datetime as dt
from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.identity import User
from app.modules.fund.adapters.orm import Unit
from app.modules.stays.adapters.orm import Ooo
from app.modules.stays.application import ooo as ooo_mod
from app.modules.stays.application.ooo import OooInvalid, OooNotFound, OooQuery
from app.modules.stays.application.view_filters import ViewError
from app.modules.stays.interface._ops import availability

BAD_ID = 10**9 + 7


def _data(unit_id: int, **kw) -> dict:
    base = {"unit_id": unit_id, "start": dt.date(2029, 3, 1), "end": dt.date(2029, 3, 3),
            "start_half": "AM", "end_half": "PM", "reason": "ремонт"}
    base.update(kw)
    return base


def test_validate_rejects_inverted_span(db, monkeypatch):
    """Защита ядра: интервал «конец раньше начала» по половинам суток — отказ."""
    unit_id = db.scalar(select(Unit.id))
    monkeypatch.setattr(ooo_mod, "ooo_span", lambda *a: (10, 5))
    with pytest.raises(OooInvalid, match="раньше начала"):
        ooo_mod.validate(availability(db), _data(unit_id), None)


def test_validate_rejects_too_long_interval(db):
    unit_id = db.scalar(select(Unit.id))
    with pytest.raises(OooInvalid, match="десяти лет"):
        ooo_mod.validate(availability(db), _data(unit_id, end=dt.date(2049, 3, 1)), None)


def test_save_unknown_ooo(db):
    with pytest.raises(OooNotFound, match="OOO не найден"):
        ooo_mod.save_ooo(availability(db), _data(1), BAD_ID)


def test_delete_unknown_ooo(db):
    with pytest.raises(OooNotFound, match="OOO не найден"):
        ooo_mod.delete_ooo(availability(db), BAD_ID, 0)


def test_query_rejects_bad_params():
    with pytest.raises(ViewError, match="раньше начала"):
        OooQuery(first=dt.date(2029, 3, 5), last=dt.date(2029, 3, 1))
    with pytest.raises(ViewError, match="asc или desc"):
        OooQuery(dir="up")
    with pytest.raises(ViewError, match="limit"):
        OooQuery(offset=-1)


def test_list_skips_rows_when_fund_empty(db):
    unit_id = db.scalar(select(Unit.id))
    row = Ooo(unit_id=unit_id, start=dt.date(2029, 3, 1), end=dt.date(2029, 3, 2),
              start_half="AM", end_half="PM", reason="тест")
    db.add(row)
    db.commit()
    try:
        resources = availability(db)
        preview = replace(resources.preview, fund=lambda *a: SimpleNamespace(parts=[], boundaries=lambda: []))
        assert ooo_mod.list_ooo(replace(resources, preview=preview), OooQuery()) == {"total": 0, "rows": []}
    finally:
        db.delete(row)
        db.commit()


def test_authors_names(db):
    uid = db.scalar(select(User.id).where(User.username == "admin"))
    assert availability(db).store.authors({uid})[uid] == "admin"


def test_authors_without_ids_is_empty(db):
    assert availability(db).store.authors(set()) == {}
