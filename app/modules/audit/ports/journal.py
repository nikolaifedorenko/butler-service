"""Чтение журнала. Границы времени включают начало и исключают конец интервала."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Filters:
    q: str
    action: str
    actor: str
    start: dt.datetime | None
    stop: dt.datetime | None


@dataclass(frozen=True)
class Entry:
    id: int
    ts: dt.datetime
    actor_name: str
    action: str
    target: str
    payload: dict


class JournalReader(Protocol):
    def count(self, filters: Filters) -> int: ...
    def entries(self, filters: Filters, limit: int, offset: int | None) -> Iterable[Entry]:
        """Без смещения — выгрузка по времени. На страницах совпадения разрешаются по id."""
        ...
    def actions(self) -> list[str]: ...
