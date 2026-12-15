"""Запросы в транзакции вызывающего сценария."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ports import records
from ..ports.card_history import CardHistory
from .orm import (
    BankAdjustment,
    BlockAssignment,
)


class SqlCardHistory:
    def __init__(self, db: Session) -> None:
        self.db = db

    def blocks(self, employee_id: int) -> Sequence[records.BlockAssignment]:
        return self.db.scalars(
            select(BlockAssignment)
            .where(BlockAssignment.employee_id == employee_id)
            .order_by(BlockAssignment.start_date)
        ).all()

    def adjustments(self, employee_id: int) -> Sequence[BankAdjustment]:
        return self.db.scalars(
            select(BankAdjustment)
            .where(BankAdjustment.employee_id == employee_id)
            .order_by(BankAdjustment.effective_date.desc(), BankAdjustment.id.desc())
        ).all()


def card_history(db: Session) -> CardHistory:
    return SqlCardHistory(db)
