"""Ветви предпросмотра (stays/application/preview.py): часть без интервала в снимке
не попадает в разницу."""
from __future__ import annotations

from app.modules.stays.application import preview


def _snap(unit):
    return preview.Snapshot(units={(1, 2): unit}, warnings=frozenset(), reservations=frozenset(), spans={})


def test_changed_pieces_skips_part_without_span():
    assert preview._changed_pieces(_snap(5), _snap(7)) == []
