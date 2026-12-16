"""Словарь смен и журнал его значений в одной транзакции."""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from app.core.principal import Principal

from ..domain.settings.types import Settings
from ..domain.types.entities import Period


class ShiftValues(Protocol):
    code: str
    name: str
    kind: str
    start_time: str
    end_time: str
    overnight: bool
    color: str
    is_working: bool
    counts_as_worked: bool
    is_default_off: bool
    doc_type: str


class ShiftRow(ShiftValues, Protocol):
    id: int
    sort_order: int
    active: bool
    archived_at: dt.date | None
    punch_in_allowed: bool
    punch_out_allowed: bool

    @property
    def planned_hours(self) -> float: ...


class RevisionRow(ShiftValues, Protocol):
    valid_from: dt.date


class RevisionStore(Protocol):
    def has_revisions(self, type_id: int) -> bool: ...
    def add_revision(self, type_id: int, valid_from: dt.date, values: dict[str, object]) -> RevisionRow: ...
    def flush(self) -> None: ...


class ShiftDictionary(RevisionStore, Protocol):
    """Изменения возвращённых строк входят в транзакцию словаря."""

    def transaction(self) -> AbstractContextManager[None]: ...
    def settings(self, period: Period) -> Settings: ...
    def codes(self) -> dict[str, dict]: ...
    def shifts(self, include_archived: bool) -> Sequence[ShiftRow]: ...
    def counts(self, ids: list[int]) -> dict[int, int]: ...
    def find(self, type_id: int) -> ShiftRow | None: ...
    def by_code(self, code: str) -> ShiftRow | None: ...
    def has_other_default(self, type_id: int) -> bool: ...
    def create(self, values: dict[str, object]) -> ShiftRow: ...
    def history(self, type_id: int) -> Sequence[RevisionRow]: ...
    def audit(self, principal: Principal, action: str, target: str, data: dict | None = None) -> None: ...
