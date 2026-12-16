"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable

from app.core.operation import Commit

from ..ports.merges import MergeStore

_factory: Callable[[Commit], MergeStore]


def configure(factory: Callable[[Commit], MergeStore]) -> None:
    global _factory
    _factory = factory


def merges(context: Commit) -> MergeStore:
    return _factory(context)
