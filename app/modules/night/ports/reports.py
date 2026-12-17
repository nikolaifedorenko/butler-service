"""Снимок обхода и операции над отчётом в сессии текущей смены."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol, TypedDict

from app.core.media_types import UploadRef
from app.core.operation import OperationStore
from app.core.principal import Principal

type DispatchLock = Callable[[], AbstractContextManager[bool]]


class CheckItem(Protocol):
    id: int
    section_id: int
    item_id: int | None
    text: str
    sort_order: int
    service_id: int | None
    service_name: str
    answer: str
    comment: str
    answered_by: int | None
    answered_by_name: str
    answered_at: dt.datetime | None
    dispatch_id: int | None
    dispatched_at: dt.datetime | None

    @property
    def section(self) -> ReportSection: ...


class ReportSection(Protocol):
    id: int
    report_id: int
    area_id: int | None
    name: str
    category: str
    zone_id: int | None
    zone_name: str
    sort_order: int
    taken_by: int | None
    taken_by_name: str
    taken_at: dt.datetime | None
    status: str
    closed_at: dt.datetime | None
    closed_by: int | None

    @property
    def items(self) -> Sequence[CheckItem]: ...


class Report(Protocol):
    id: int
    date: dt.date
    shift_label: str
    status: str
    closed_at: dt.datetime | None
    close_reason: str
    reopened_at: dt.datetime | None
    result: str
    cars_step_done: bool

    @property
    def areas(self) -> Sequence[ReportSection]: ...


class Interception(Protocol):
    id: int
    section_id: int
    ts: dt.datetime
    from_user_name: str
    to_user_name: str


class NewSection(TypedDict):
    report_id: int
    area_id: int | None
    name: str
    category: str
    snapshot: list[dict]
    sort_order: int


class AreaSnapshot(NewSection):
    zone_id: int | None
    zone_name: str


class NewItem(TypedDict):
    section_id: int
    item_id: int | None
    zone_item_id: int | None
    text: str
    sort_order: int
    service_id: int | None
    service_name: str


class ReportReader(Protocol):
    def by_id(self, report_id: int, *, with_areas: bool = False) -> Report | None: ...
    def by_date(self, day: dt.date, *, with_areas: bool = False) -> Report | None: ...
    def archive(self, limit: int) -> Iterable[Report]: ...
    def interceptions(self, report_id: int) -> Iterable[Interception]: ...
    def photos(self, kind: str, ids: list[int]) -> dict[int, list[dict]]: ...
    # Абсолютные пути для документа. Пустой путь или пропуск означает недоступное вложение.
    def photo_paths(self, ids: list[int]) -> dict[int, str]: ...
    def company(self) -> str: ...


class ReportStore(OperationStore, ReportReader, Protocol):
    def lock_schedule(self) -> None: ...
    def start_date(self) -> dt.date | None: ...
    def earliest_date(self) -> dt.date | None: ...
    def save_start_date(self, day: dt.date) -> None: ...
    def may_reopen_any(self, principal: Principal) -> bool: ...
    def save_item_photo(self, item_id: int, ref: UploadRef, user_id: int, name: str) -> tuple[int, str]: ...
    def add_report(self, day: dt.date) -> Report: ...
    def add_section(self, snapshot: NewSection) -> ReportSection: ...
    def add_item(self, snapshot: NewItem) -> None: ...
    def flush(self) -> None: ...
    def dates_through(self, day: dt.date) -> set[dt.date]: ...
    def auto_close_candidates(self) -> Iterable[tuple[int, dt.date]]: ...
    def lock_report(self, report_id: int, *, with_areas: bool) -> Report | None: ...
    def section_report_id(self, section_id: int) -> int | None: ...
    def item_section_id(self, item_id: int) -> int | None: ...
    def section(self, section_id: int, *, refresh: bool = False, with_items: bool = False) -> ReportSection | None: ...
    def item(self, item_id: int) -> CheckItem | None: ...
    def cars_section(self, report_id: int) -> ReportSection | None: ...
    def intercept(self, section: ReportSection, user_id: int, name: str) -> None: ...
    def lock_items(self, ids: list[int]) -> Iterable[CheckItem]: ...
    def release_group(self, group_id: int) -> None: ...
    def expire_all(self) -> None: ...


@dataclass(frozen=True, slots=True)
class ReportExport:
    """Все части документа читаются из текущей сессии."""
    reader: ReportReader
    describe: Callable[[Report], dict]
    defects: Callable[[Report], dict]
    journal: Callable[[int], list[dict]]
