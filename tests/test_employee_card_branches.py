"""Ветви табельной части карточки сотрудника (timesheet/application/employee_card.py):
подпись блока графика (без шаблона, валидный шаблон, отказ валидации), значение
рабочего дня при сбое чтения шаблона."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from app.modules.timesheet.application import employee_card as ec
from app.modules.timesheet.composition import card_ports
from app.modules.timesheet.models import BlockAssignment

DAY = dt.date(2029, 3, 1)


def _block(pattern):
    return BlockAssignment(employee_id=1, group="Смена 1", start_date=DAY, end_date=None, pattern=pattern)


def test_block_label_variants():
    assert ec._block_label(_block({})) == ""
    assert ec._block_label(_block({"kind": "week5", "off_weekdays": [5, 6]})) == "Пятидневка, выходные: сб, вс"
    assert ec._block_label(_block({"kind": "week5", "off_weekdays": []})) == ""   # отказ валидации


def test_current_value_empty_on_read_failure(db, monkeypatch):
    """Сбой чтения шаблона на сегодня — пустое значение, исключение наружу не идёт."""

    def boom(*args, **kwargs):
        raise RuntimeError("настройки сломаны")

    monkeypatch.setattr(ec, "pattern_for_date", boom)
    assert ec.current_value(card_ports(db), SimpleNamespace(id=1)) == ""
