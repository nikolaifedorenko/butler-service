"""Ветви OOO (stays/application/ooo_edit.py): дата вне диапазона 2000–2200 — отказ."""
from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from app.modules.stays.application.ooo_edit import OooIn


def test_ooo_date_out_of_range_is_rejected():
    with pytest.raises(ValidationError, match="2000–2200"):
        OooIn(unit_id=1, start=dt.date(1999, 12, 31), end=dt.date(2029, 1, 10), reason="архив")
