"""Контракт хранения данных одной операции."""

from __future__ import annotations

from typing import Protocol

from app.core.operation import OperationStore


class BatchTransaction(OperationStore, Protocol):
    def rollback(self) -> None: ...
