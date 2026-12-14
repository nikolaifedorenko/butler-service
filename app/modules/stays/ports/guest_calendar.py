"""Календарь получает снимок профилей и доступ к покрытию выбранных ночей."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class EventGuest:
    name: str
    birth_date: dt.date | None
    special_dates: list[dict]
    special: bool
    vip_code_id: int | None


@dataclass(frozen=True)
class EventCode:
    id: int
    code: str
    archived: bool


@dataclass(frozen=True)
class EventOccupant:
    guest_id: int
    date_from: dt.date
    date_to: dt.date


@dataclass(frozen=True)
class EventWindow:
    occupants: dict[int, list[EventOccupant]]
    status: dict[int, str]
    butlers: Callable[[int, int, dt.date], tuple[int, ...]]
    label: Callable[[int, dt.date], str]


class CalendarReader(Protocol):
    """scope — сотрудник, чьи гости доступны. None — все профили."""

    def visible(self, scope: int | None) -> dict[int, EventGuest]: ...
    def owned(self, employee_id: int) -> set[int]: ...
    def weddings(self, scope: int | None, first: dt.date) -> list[tuple[int, int, dt.date | None]]: ...
    def codes(self, ids: set[int] | None) -> list[EventCode]: ...
    def window(self, first: dt.date, last: dt.date, ids: set[int]) -> EventWindow: ...
