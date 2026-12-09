"""Ветви запретов правки батлером (stays/application/mine.py): переезды и закрепления
документа брони менять нельзя."""
from __future__ import annotations

import pytest

from app.modules.stays.application import mine


def _doc(**kw):
    doc = {"number": "R1", "check_in": "2029-03-01", "check_out": "2029-03-05", "early": False,
           "late": False, "category_id": 1, "label_id": None, "customer": "",
           "paid_category_id": None, "escort_mode": "rules", "vip_code_id": None, "group_id": None,
           "moves": [], "pins": [], "occupants": []}
    doc.update(kw)
    return doc


def test_changed_moves_are_rejected(db):
    """Изменённый переезд (дата/категория) — отказ, батлеру закрыт."""
    with pytest.raises(mine.MineForbidden, match="только состав"):
        mine.check_reservation_change(db, _doc(), _doc(moves=[{"move_date": "2029-03-02",
                                                               "category_id": 2}]))


def test_pins_are_rejected(db):
    """Закрепления частей в документе — отказ, батлеру закрыто."""
    with pytest.raises(mine.MineForbidden, match="только состав"):
        mine.check_reservation_change(db, _doc(), _doc(pins=[{"seg_index": 0, "unit_id": 5}]))
