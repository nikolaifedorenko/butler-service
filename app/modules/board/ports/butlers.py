"""Снимок покрытия для шахматки батлеров. Имена и объекты уже разрешены на ночь."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Assignment:
    rid: int
    label: str
    guest: str | None
    employees: tuple[int, ...]


@dataclass
class Duty:
    days: list[dt.date]
    names: dict[int, str]
    escorts: set[int]
    shifts: dict[tuple[int, dt.date], tuple[str | None, bool]]
    codes: frozenset[str]
    limit: float
    assignments: dict[dt.date, list[Assignment]]
    loads: dict[dt.date, dict[int, float]]
    warnings: dict[dt.date, list[tuple[int | None, str]]]


class ButlerReader(Protocol):
    def duty(self, first: dt.date, last: dt.date) -> Duty: ...
