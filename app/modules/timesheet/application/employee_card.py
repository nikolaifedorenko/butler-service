"""Табельная часть карточки сотрудника: банк часов, блоки графика, значение рабочего дня.

Карточку показывает модуль employees; что относится к Табелю и Графику, считает этот файл.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import local_date
from app.modules.timesheet.composition import schedule_config

from ..ports.calculations import ClosingReader
from .bank_entries import adjustment_dict, bank_as_of
from .base_schedule import parse_pattern, pattern_for_date, validate_pattern_label
from .catalog import BankAdjustment, BlockAssignment


def _block_label(b: BlockAssignment) -> str:
    pat = parse_pattern(b.pattern)
    if not pat:
        return ""
    try:
        return validate_pattern_label(pat)
    except ValueError:
        return ""


def current_value(db: Session, emp) -> str:
    """Значение рабочего дня сотрудника на сегодня: своё из истории переводов либо значение
    блока из настроек объекта."""
    try:
        pat = pattern_for_date(schedule_config(db), emp, local_date())
        return (pat.get("value") or "").strip()
    except Exception:
        return ""


def history(db: Session, emp, closing: ClosingReader) -> dict:
    """Блоки графика с датами, значение рабочего дня, корректировки банка и банк на сегодня."""
    blocks = db.scalars(select(BlockAssignment).where(BlockAssignment.employee_id == emp.id)
                        .order_by(BlockAssignment.start_date)).all()
    adjustments = db.scalars(select(BankAdjustment).where(
        BankAdjustment.employee_id == emp.id).order_by(
        BankAdjustment.effective_date.desc(), BankAdjustment.id.desc())).all()
    return {
        "blocks": [{"group": b.group, "start": b.start_date.isoformat(),
                    "end": b.end_date.isoformat() if b.end_date else None,
                    "pattern_label": _block_label(b)} for b in blocks],
        "current_value": current_value(db, emp),
        "bank_adjustments": [adjustment_dict(a) for a in adjustments],
        "bank_now": bank_as_of(closing, emp.id),
    }
