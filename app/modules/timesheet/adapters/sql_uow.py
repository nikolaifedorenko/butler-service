"""UnitOfWork (7.3): транзакция либо точка сохранения во внешней транзакции."""
from __future__ import annotations

from types import TracebackType

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import transaction

from ..ports.unit_of_work import StorageConflictError


class SqlUnitOfWork:
    def __init__(self, db: Session) -> None:
        self.db = db

    def __enter__(self) -> SqlUnitOfWork:
        self._transaction = transaction(self.db)
        self._transaction.__enter__()
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        try:
            self._transaction.__exit__(exc_type, exc, tb)
        except IntegrityError as conflict:
            # страховка отложенного flush: конкурентная запись нарушила уникальность —
            # откат и контрактный сигнал порта
            raise StorageConflictError(str(getattr(conflict, "orig", conflict))) from conflict
