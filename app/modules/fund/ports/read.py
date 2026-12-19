"""Чтение фонда в уже открытой сессии без захвата блокировок и записи."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol

from ..domain.snapshots import FundSnapshot


@dataclass(frozen=True)
class Version:
    id: int
    valid_from: dt.date
    status: str
    rev: int
    base_version_id: int | None
    note: str
    published_at: dt.datetime | None


@dataclass(frozen=True)
class Kind:
    id: int
    title: str
    sort_order: int
    expanded: bool
    archived: bool


@dataclass(frozen=True)
class FlagGroup:
    id: int
    title: str
    multiple: bool
    required: bool
    show: bool
    symbol: str
    color: str
    sort_order: int


class Flag(Protocol):
    """Минимальный набор полей для экрана и выгрузки, в том числе при замене фонда."""

    @property
    def group_id(self) -> int | None: ...

    @property
    def id(self) -> int: ...

    @property
    def title(self) -> str: ...

    @property
    def color(self) -> str: ...

    @property
    def sort_order(self) -> int: ...

    @property
    def archived(self) -> bool: ...


class VersionReader(Protocol):
    def published(self, first: dt.date, last: dt.date) -> list[FundSnapshot]: ...
    def snapshot(self, version_id: int) -> FundSnapshot: ...
    def boundaries(self, window: tuple[dt.date, dt.date] | None) -> list[dt.date]: ...
    def category_exists(self, category_id: int) -> bool: ...
    def unit_exists(self, unit_id: int) -> bool: ...


class FundReader(VersionReader, Protocol):
    def version(self, version_id: int) -> Version | None: ...
    def versions(self) -> list[tuple[Version, str | None]]: ...
    def draft(self) -> Version | None: ...
    def flag_groups(self) -> list[FlagGroup]: ...
    def flags(self) -> list[Flag]: ...
    def kinds(self) -> list[Kind]: ...
    def predecessors(self, version_id: int) -> list[tuple[int, int]]: ...
