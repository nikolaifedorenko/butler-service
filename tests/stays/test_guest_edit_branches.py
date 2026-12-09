"""Ветви правки гостя (stays/application/guest_edit.py): данные без особых дат
проходят как есть."""
from __future__ import annotations

from app.modules.stays.application import guest_edit


def test_data_without_special_dates_passthrough():
    data = {"last_name": "Прозрачный", "phone": "+7999"}
    assert guest_edit._data(data) is data
