"""Запросы в транзакции вызывающего сценария."""

from __future__ import annotations

from contextlib import AbstractContextManager

from sqlalchemy.orm import Session

from app.core.db import transaction

from ..ports.batch_transaction import BatchTransaction


class SqlBatchTransaction:
    def __init__(self, db: Session) -> None:
        self.db = db

    def rollback(self) -> None:
        self.db.rollback()

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)


def batch_transaction(db: Session) -> BatchTransaction:
    return SqlBatchTransaction(db)
