"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable

from app.core.operation import Commit

from ..ports.occupancy import Occupancy

_factory: Callable[[Commit], Occupancy]


def configure(factory: Callable[[Commit], Occupancy]) -> None:
    global _factory
    _factory = factory


def occupancy(context: Commit) -> Occupancy:
    return _factory(context)
