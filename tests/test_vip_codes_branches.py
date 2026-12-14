"""Ветви справочника VIP-кодов (guests/application/vip_codes.py): коэффициент
(не число, bool, бесконечность, вне диапазона), порядок (bool, не целое, вне
диапазона), длинное название, «сопровождается» не да/нет."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.fund.application.fund import FundConflict, FundError
from app.modules.guests.adapters.dictionaries import SqlGuestDictionaries
from app.modules.guests.application import vip_codes as vc


def test_factor_rejects_garbage_and_out_of_range():
    for bad in ("abc", True, float("inf"), float("nan"), 0.001, 1000):
        with pytest.raises(FundError, match="Коэффициент"):
            vc._factor(bad)
    assert vc._factor(1.5) == Decimal("1.50")
    assert vc._factor(2) == Decimal("2.00")


def test_sort_order_rejects_non_int_and_out_of_range():
    for bad in (True, "x", 5.5, -100001, 100001):
        with pytest.raises(FundError, match="Порядок"):
            vc._sort_order(bad)
    assert vc._sort_order(50) == 50
    assert vc._sort_order(-100_000) == -100_000     # границы диапазона — допустимы


def test_save_code_rejects_long_title(db):
    with pytest.raises(FundError, match="80"):
        vc.save_code(SqlGuestDictionaries(db), {"code": "70000101", "title": "x" * 81}, None)


def test_save_code_rejects_non_bool_escorted(db):
    with pytest.raises(FundError, match="Сопровождается"):
        vc.save_code(SqlGuestDictionaries(db), {"code": "70000102", "title": "тест", "escorted": "да"}, None)


def test_save_code_conflict_on_taken_code(db):
    existing = vc.save_code(SqlGuestDictionaries(db), {"code": "70000103", "title": "первый"}, None)
    try:
        with pytest.raises(FundConflict, match="уже есть"):
            vc.save_code(SqlGuestDictionaries(db), {"code": "70000103", "title": "другой"}, None)
    finally:
        from sqlalchemy import delete

        from app.modules.guests.application.catalog import VipCode

        db.execute(delete(VipCode).where(VipCode.id == existing))
        db.commit()
