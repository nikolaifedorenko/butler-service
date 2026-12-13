"""Контракты хранения заданий и границ транзакций воркера."""
from __future__ import annotations

import datetime as dt
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class NewJob:
    name: str
    payload: dict
    run_at: dt.datetime
    max_attempts: int
    schedule_name: str | None
    request_id: str | None
    subject_id: int | None


@dataclass(frozen=True)
class Claimed:
    """Снимок взятой задачи, доступный после фиксации."""

    id: int
    name: str
    payload: dict
    attempts: int
    max_attempts: int
    request_id: str | None
    subject_id: int | None


@dataclass(frozen=True)
class Expired:
    """Сведения о просроченной попытке без загрузки данных в журнал."""

    id: int
    name: str
    attempts: int
    max_attempts: int
    request_id: str | None
    subject_id: int | None


class JobWriter(Protocol):
    def add(self, job: NewJob, *, commit: bool) -> int:
        """При commit=False только отправить изменения в БД, оставив транзакцию открытой."""
        ...


class QueueStore(JobWriter, Protocol):
    def commit(self) -> None: ...
    def flush(self) -> None: ...
    def rollback(self) -> None: ...

    def lock_next(self, moment: dt.datetime) -> bool:
        """Заблокировать ближайшую готовую строку без ожидания занятых строк и без смены статуса."""
        ...

    def start_locked(self, moment: dt.datetime, until: dt.datetime) -> Claimed: ...
    def finish_active(self, job: Claimed, moment: dt.datetime) -> bool: ...
    def fail_active(self, job: Claimed, moment: dt.datetime, error: str, retry_at: dt.datetime | None) -> str | None: ...
    def lock_expired(self, moment: dt.datetime) -> list[Expired]: ...
    def recover(self, job_id: int, status: str, moment: dt.datetime, reason: str) -> None: ...


class WorkerSessions[Context](Protocol):
    """Для каждой попытки отдельный контекст обработчика. Завершение входит в его транзакцию."""

    def control(self) -> AbstractContextManager[QueueStore]: ...
    def attempt(self) -> AbstractContextManager[tuple[QueueStore, Context]]: ...
