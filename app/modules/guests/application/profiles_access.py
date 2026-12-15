"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""
from collections.abc import Callable
from typing import Any

from ..ports.profiles import Profiles

_factory: Callable[[Any], Profiles]


def configure(factory: Callable[[Any], Profiles]) -> None:
    global _factory
    _factory = factory


def profiles(context: object) -> Profiles:
    return _factory(context)
