"""Ветви родственных связей (guests/application/family.py): пустые множества — пусто.

Второй проход relatives_among (kin кандидата против проживающих) недостижим по
построению: kin симметричен во всех конструируемых топологиях (проверено по
графам parent/spouse/partner с former-связями и глубиной до предела GENERATIONS) —
ветвь остаётся защитной."""
from __future__ import annotations

from app.modules.guests.application.family import relatives_among


def test_relatives_among_empty_sets(db):
    assert relatives_among(db, set(), {1}) == set()
    assert relatives_among(db, {1}, set()) == set()
