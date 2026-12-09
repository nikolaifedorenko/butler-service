"""Ветви справочника фонда (fund/application/fund.py): запись по несуществующему
id — FundError с текстом «не найдено»."""
from __future__ import annotations

import pytest

from app.modules.fund.application import fund
from app.modules.fund.application.catalog import CategoryKind


def test_upsert_row_missing_record_is_fund_error(db):
    with pytest.raises(fund.FundError, match="не найдено"):
        fund.upsert_row(db, CategoryKind, 10**9, {"title": "X"}, ("title",), "Вид не найдено")
