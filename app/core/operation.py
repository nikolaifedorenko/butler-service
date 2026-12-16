"""Общая граница записи отчёта и журнала доставки."""
from __future__ import annotations

import functools
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Concatenate, Protocol

from .principal import Principal


class Commit(Protocol):
    """Контекст одной операции. Явная фиксация нужна до выхода в сеть."""

    def commit(self) -> None: ...


class OperationStore(Protocol):
    """Аудит использует ту же транзакцию, что и операция."""

    def transaction(self) -> AbstractContextManager[None]: ...
    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None: ...


class AtomicDecorator(Protocol):
    def __call__[**P, R](self, operation: Callable[Concatenate[Commit, P], R]) -> Callable[Concatenate[Commit, P], R]: ...


def atomic(store: Callable[[Commit], OperationStore]) -> AtomicDecorator:
    """Открыть границу на время вызова, сохраняя вложенные точки отката."""

    def decorate[**P, R](operation: Callable[Concatenate[Commit, P], R]) -> Callable[Concatenate[Commit, P], R]:
        @functools.wraps(operation)
        def run(db: Commit, *args: P.args, **kwargs: P.kwargs) -> R:
            with store(db).transaction():
                return operation(db, *args, **kwargs)

        return run

    return decorate
