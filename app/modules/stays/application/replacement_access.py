"""Реализация подключается при сборке и разделяет транзакцию с остальными портами."""

from collections.abc import Callable

from app.core.operation import Commit
from app.modules.fund.ports.drafts import KindRow
from app.modules.guests.ports.profiles import Guest

from ..ports.replacement import Replacement

_factory: Callable[[Commit], Replacement[Guest, KindRow]]


def configure(factory: Callable[[Commit], Replacement[Guest, KindRow]]) -> None:
    global _factory
    _factory = factory


def replacement(context: Commit) -> Replacement[Guest, KindRow]:
    return _factory(context)
