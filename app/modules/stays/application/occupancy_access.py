"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable
from typing import Any

from ..ports.occupancy import Occupancy

_factory: Callable[[Any], Occupancy]


def configure(factory: Callable[[Any], Occupancy]) -> None:
    global _factory
    _factory = factory


def occupancy(context: object) -> Occupancy:
    return _factory(context)
