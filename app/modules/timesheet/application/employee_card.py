"""Табельная часть карточки сотрудника: банк часов, блоки графика, значение рабочего дня.

Карточку показывает модуль employees; что относится к Табелю и Графику, считает этот файл.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.time import local_date

from ..ports.calculations import ClosingReader
from ..ports.card_history import CardHistory
from ..ports.grid import ScheduleConfig
from ..ports.records import (
    BlockAssignment,
)
from .bank_entries import adjustment_dict, bank_as_of
from .base_schedule import parse_pattern, pattern_for_date, validate_pattern_label


@dataclass(frozen=True)
class CardPorts:
    history: CardHistory
    config: ScheduleConfig


def _block_label(b: BlockAssignment) -> str:
    pat = parse_pattern(b.pattern)
    if not pat:
        return ""
    try:
        return validate_pattern_label(pat)
    except ValueError:
        return ""


def current_value(deps: CardPorts, emp) -> str:
    """Значение рабочего дня сотрудника на сегодня: своё из истории переводов либо значение
    блока из настроек объекта."""
    try:
        pat = pattern_for_date(deps.config, emp, local_date())
        return (pat.get("value") or "").strip()
    except Exception:
        return ""


def history(deps: CardPorts, emp, closing: ClosingReader) -> dict:
    """Блоки графика с датами, значение рабочего дня, корректировки банка и банк на сегодня."""
    store = deps.history
    blocks = store.blocks(emp.id)
    adjustments = store.adjustments(emp.id)
    return {
        "blocks": [{"group": b.group, "start": b.start_date.isoformat(),
                    "end": b.end_date.isoformat() if b.end_date else None,
                    "pattern_label": _block_label(b)} for b in blocks],
        "current_value": current_value(deps, emp),
        "bank_adjustments": [adjustment_dict(a) for a in adjustments],
        "bank_now": bank_as_of(closing, emp.id),
    }
