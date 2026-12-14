"""Снимки и контракты чтения гостей в пределах одной операции."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

MAX_LIMIT = 200


@dataclass(frozen=True)
class PageParams:
    q: str = ""
    special: bool = False
    vip_code_id: int | None = None
    stayed_from: dt.date | None = None
    stayed_to: dt.date | None = None
    birthday_days: int | None = None
    sort: str = "name"
    dir: Literal["asc", "desc"] = "asc"
    offset: int = 0
    limit: int = MAX_LIMIT


@dataclass(frozen=True)
class DirectoryEntry:
    id: int
    name: str
    special: bool
    gender: str
    phone: str
    code: str | None
    archived: bool | None
    last: dt.date | None
    stays: int | None


class GuestDirectory(Protocol):
    def page(self, query: PageParams, today: dt.date, excluded: tuple[str, ...]) -> tuple[int, list[DirectoryEntry]]: ...


@dataclass(frozen=True)
class AuditEntry:
    ts: dt.datetime
    actor_name: str
    action: str
    diff: dict


@dataclass(frozen=True)
class Visit:
    id: int
    reservation_id: int
    date_from: dt.date
    date_to: dt.date
    role: str


@dataclass(frozen=True)
class Booking:
    id: int
    number: str
    status: str
    group_id: int | None


@dataclass(frozen=True)
class Coverage:
    id: int
    day: dt.date
    employee_id: int
    reservation_id: int | None
    group_id: int | None


@dataclass(frozen=True)
class Butler:
    id: int
    full_name: str
    short_name: str


class GuestHistory(Protocol):
    def audit(self, rid: int) -> list[AuditEntry]: ...
    def names(self, ids: set[int]) -> dict[int, str]: ...
    def visits(self, gid: int) -> list[Visit]: ...
    def bookings(self, ids: set[int], statuses: tuple[str, ...] | None = None) -> dict[int, Booking]: ...
    def assignments(self, ids: set[int]) -> list[tuple[int, int | None]]: ...
    def unit_labels(self, first: dt.date, last: dt.date) -> Callable[[int, dt.date], str | None]: ...
    def coverage(self, ids: set[int], groups: set[int]) -> list[Coverage]: ...
    def picks(self, ids: set[int]) -> list[tuple[int, int]]: ...
    def staff(self, ids: set[int]) -> dict[int, Butler]: ...


@dataclass(frozen=True)
class GuestAccess:
    owns: Callable[[int, int], bool]
    link: Callable[[int], tuple[int, int] | None]
    reservation_ids: Callable[[int], set[int]]


class GuestProfile(Protocol):
    @property
    def id(self) -> int: ...
    def profile(self) -> dict: ...
    def extra(self) -> dict: ...
    def links(self) -> list[dict]: ...


@dataclass(frozen=True)
class GuestReaders[G]:
    directory: GuestDirectory
    history: GuestHistory
    access: GuestAccess
    profile: Callable[[G], GuestProfile]
