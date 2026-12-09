"""Ветви перевода броней при публикации фонда (stays/application/fund_publish.py):
бронь не найдена, категория перевода отсутствует в фонде версии."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from app.modules.fund.application.fund import FundError
from app.modules.stays.adapters.orm import Reservation
from app.modules.stays.application import fund_publish

VERSION = SimpleNamespace(valid_from=dt.date(2029, 3, 1), id=1)


def test_transfer_unknown_reservation_is_rejected(db):
    with pytest.raises(FundError, match="бронь для перевода не найдена"):
        fund_publish._transfer(db, SimpleNamespace(), VERSION, fund_publish.Transfer(10**9, 1), set())


def test_transfer_unknown_category_is_rejected(db):
    reservation = Reservation(number="TR1", check_in=dt.date(2029, 3, 2), check_out=dt.date(2029, 3, 5),
                              category_id=1, search_text="tr1")
    db.add(reservation)
    db.flush()
    try:
        with pytest.raises(FundError, match="категории перевода нет"):
            fund_publish._transfer(db, SimpleNamespace(), VERSION, fund_publish.Transfer(reservation.id, 10**9),
                                   set())
    finally:
        db.rollback()
