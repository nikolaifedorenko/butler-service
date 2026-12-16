"""Снимки задач, условия выборки и операции с общей транзакцией запроса."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from app.core.principal import Principal


@dataclass
class NewTask:
    title: str
    description: str
    due_at: dt.datetime
    assignee_id: int
    author_user_id: int
    author_employee_id: int | None
    author_name: str
    source_kind: str | None
    source_guest_id: int | None
    source_reservation_id: int | None
    source_event_date: dt.date | None


@dataclass
class TaskData(NewTask):
    id: int
    status: str
    revision: int


@dataclass(frozen=True)
class Event:
    id: int
    kind: str
    at: dt.datetime
    actor_name: str
    text: str


@dataclass(frozen=True)
class Mine:
    employee_id: int | None


@dataclass(frozen=True)
class Team:
    manage_all: bool
    author_id: int
    impersonated: bool
    employee_id: int | None
    targets: tuple[int, ...]


type Pair = tuple[str, str]
type StayLink = tuple[int, int | None, int | None]


class SourceStore(Protocol):
    def owned_among(self, employee_id: int, ids: set[int]) -> set[int]: ...
    def lock_fund(self) -> None: ...
    def lock_guest(self, guest_id: int) -> bool: ...
    def lock_reservation(self, reservation_id: int) -> bool: ...
    def stay_links(self) -> Iterable[StayLink]: ...
    def repoint_guest_sources(self, keep_id: int, drop_id: int) -> int: ...


class AssignmentReader(Protocol):
    def is_current(self, task_id: int, assignee_id: int, assignment_id: int) -> bool: ...


class TaskStore(SourceStore, AssignmentReader, Protocol):
    def transaction(self) -> AbstractContextManager[None]: ...
    def assignable(self, *, manage_all: bool, role: str | None) -> dict[int, str]: ...
    def list_tasks(self, scope: Mine | Team, active_only: bool) -> list[tuple[TaskData, str]]: ...
    def load(self, task_id: int, *, lock: bool) -> TaskData | None: ...
    def employee_name(self, employee_id: int) -> str: ...
    def history(self, task_id: int) -> list[Event]: ...
    def create(self, task: NewTask) -> TaskData: ...
    def update_locked(self, task: TaskData) -> None: ...
    def add_event(self, task_id: int, kind: str, actor_id: int, actor_name: str, message: str) -> int: ...
    def roles(self) -> list[Pair]: ...
    def rules(self) -> list[Pair]: ...
    def lock_rules(self) -> set[str]: ...
    def replace_rules(self, pairs: list[Pair]) -> None: ...
    def audit_rules(self, principal: Principal, before: list[Pair], after: list[Pair]) -> None: ...
