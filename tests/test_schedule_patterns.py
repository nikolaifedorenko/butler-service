"""Разбор произвольного цикла графика (schedule_patterns.parse_custom_cycle)."""
from __future__ import annotations

import pytest

from app.modules.timesheet.application.schedule_patterns import parse_custom_cycle


@pytest.mark.parametrize(("cycle", "expected"), [
    ("РРВВВВРР", [True, True, False, False, False, False, True, True]),
    ("11000011", [True, True, False, False, False, False, True, True]),
    ("Р Р В В", [True, True, False, False]),
    ("р,В;р в", [True, False, True, False]),
    ("w v", [True, False]),
    ("я -", [True, False]),
    ("r0r", [True, False, True]),
    ("1+1", [True, True, True]),
])
def test_parse_cycle_notations(cycle, expected):
    assert parse_custom_cycle(cycle) == expected


def test_parse_cycle_empty_and_separators_only():
    with pytest.raises(ValueError, match="Пустой цикл"):
        parse_custom_cycle("   ")
    with pytest.raises(ValueError, match="Пустой цикл"):
        parse_custom_cycle(",,;")


def test_parse_cycle_unknown_symbol_in_tokens_and_solid():
    with pytest.raises(ValueError, match="Непонятный символ цикла: «х»"):
        parse_custom_cycle("Р Х")
    with pytest.raises(ValueError, match="Непонятный символ цикла: «х»"):
        parse_custom_cycle("РХР")


def test_parse_cycle_without_work_days():
    with pytest.raises(ValueError, match="нет рабочих дней"):
        parse_custom_cycle("ВВВ")
