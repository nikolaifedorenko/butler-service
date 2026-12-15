"""Запросы в транзакции вызывающего сценария."""

from __future__ import annotations

from contextlib import AbstractContextManager

from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction

from ..ports.batch_transaction import BatchTransaction


class SqlBatchTransaction:
    def __init__(self, db: Session) -> None:
        self.db = db

    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None:
        audit(self.db, principal, action, target, payload)

    def rollback(self) -> None:
        self.db.rollback()

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)


def batch_transaction(db: Session) -> BatchTransaction:
    return SqlBatchTransaction(db)
