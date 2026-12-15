"""Контракт хранения данных одной операции."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Protocol


class BatchTransaction(Protocol):
    def rollback(self) -> None: ...
    def transaction(self) -> AbstractContextManager[None]: ...
