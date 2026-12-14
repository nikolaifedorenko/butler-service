"""Ветви настраиваемых полей гостя и брони (guests/application/guest_fields.py):
отказы валидации мишени и типа поля, конфликт кода."""
from __future__ import annotations

import pytest

from app.modules.fund.application.fund import FundConflict, FundError
from app.modules.guests.adapters.dictionaries import SqlGuestDictionaries
from app.modules.guests.application import guest_fields as gf


def test_save_field_rejects_unknown_target_and_kind(db):
    with pytest.raises(FundError, match="гостю или к брони"):
        gf.save_field(SqlGuestDictionaries(db), {"target": "x", "kind": "text", "code": "c1", "title": "Поле"}, None)
    with pytest.raises(FundError, match="Неизвестный тип поля"):
        gf.save_field(SqlGuestDictionaries(db), {"target": "guest", "kind": "text-long", "code": "c1", "title": "Поле"}, None)


def test_save_field_rejects_duplicate_code(db):
    data = {"target": "guest", "kind": "text", "code": "dup", "title": "Поле"}
    gf.save_field(SqlGuestDictionaries(db), data, None)
    db.flush()
    try:
        with pytest.raises(FundConflict, match="таким кодом уже есть"):
            gf.save_field(SqlGuestDictionaries(db), data, None)
    finally:
        db.rollback()      # убирает созданное поле — вне транзакции сценария
