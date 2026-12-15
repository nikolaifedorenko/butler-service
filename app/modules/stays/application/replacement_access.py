"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable
from typing import Any

from app.modules.fund.ports.drafts import KindRow
from app.modules.guests.ports.profiles import Guest

from ..ports.replacement import Replacement

_factory: Callable[[Any], Replacement[Guest, KindRow]]


def configure(factory: Callable[[Any], Replacement[Guest, KindRow]]) -> None:
    global _factory
    _factory = factory


def replacement(context: object) -> Replacement[Guest, KindRow]:
    return _factory(context)
