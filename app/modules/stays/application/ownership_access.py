"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable
from typing import Any

from app.modules.guests.ports.profiles import Guest

from ..ports.ownership import Ownership

_factory: Callable[[Any], Ownership[Guest]]


def configure(factory: Callable[[Any], Ownership[Guest]]) -> None:
    global _factory
    _factory = factory


def ownership(context: object) -> Ownership[Guest]:
    return _factory(context)
