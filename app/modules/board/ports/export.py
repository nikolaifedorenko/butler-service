"""Данные выгрузки. Сведения о гостях и логистика нужны только полной версии."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from app.core.principal import Principal

from .placement import Reservation
from .views import Trip


@dataclass
class Details:
    assignments: list[tuple[dt.date, int, str]]
    occupants: dict[int, list[str]]
    logistics: list[Trip]


class ExportReader[Views](Protocol):
    @property
    def board(self) -> Views: ...
    def reservations(self, ids: list[int]) -> dict[int, Reservation]: ...
    def details(self, ids: list[int], first: dt.date, last: dt.date) -> Details: ...
    def no_shows(self, first: dt.date, last: dt.date) -> list[dt.date]: ...


class ExportOperation[Reader](Protocol):
    """Чтение, права и аудит относятся к одной сессии. Границы задаёт сценарий."""

    @property
    def reader(self) -> Reader: ...
    def transaction(self) -> AbstractContextManager[None]: ...
    def permissions(self, principal: Principal) -> set[str]: ...
    def record(self, principal: Principal, target: str, payload: dict[str, object]) -> None: ...
