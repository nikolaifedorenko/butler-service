"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable
from typing import Any

from ..ports.merges import MergeStore

_factory: Callable[[Any], MergeStore]


def configure(factory: Callable[[Any], MergeStore]) -> None:
    global _factory
    _factory = factory


def merges(context: object) -> MergeStore:
    return _factory(context)
