"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable

from app.core.operation import Commit
from app.modules.guests.ports.profiles import Guest

from ..ports.ownership import Ownership

_factory: Callable[[Commit], Ownership[Guest]]


def configure(factory: Callable[[Commit], Ownership[Guest]]) -> None:
    global _factory
    _factory = factory


def ownership(context: Commit) -> Ownership[Guest]:
    return _factory(context)
