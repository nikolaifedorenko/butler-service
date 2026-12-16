"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""
from collections.abc import Callable

from app.core.operation import Commit

from ..ports.profiles import Profiles

_factory: Callable[[Commit], Profiles]


def configure(factory: Callable[[Commit], Profiles]) -> None:
    global _factory
    _factory = factory


def profiles(context: Commit) -> Profiles:
    return _factory(context)
