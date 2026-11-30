"""Очередь: положить задачу, взять следующую, отметить результат, вернуть зависшие.

Взятие — ``SELECT … FOR UPDATE SKIP LOCKED``: несколько воркеров не берут одну задачу и не ждут
друг друга. Ничего, кроме собственных строк очереди, модуль не трогает; ``commit`` здесь — граница
операции очереди (каждая фиксируется сразу: задачу видят все воркеры).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Update, select, update
from sqlalchemy.orm import Session

from app.core.request_trace import request_id, trace_event
from app.core.time import now as _now

from ..adapters.orm import DONE, FAILED, QUEUED, RUNNING, Job
from ..domain.retry import retry_delay

now_moment = _now                     # текущий момент; подменяется в тестах
DEFAULT_LEASE_SECONDS = 900
STALE_ERROR = "воркер не завершил задачу в срок (процесс прерван?)"


@dataclass(frozen=True)
class Claimed:
    """Взятая в работу задача: данные, а не строка ORM — после фиксации сессия её просрочит."""

    id: int
    name: str
    payload: dict
    attempts: int
    max_attempts: int
    request_id: str | None
    subject_id: int | None


def _trace_fields(job: Job | Claimed) -> dict[str, int | str | None]:
    return {"job_id": job.id, "job_name": job.name, "attempt": job.attempts,
            "request_id": job.request_id, "subject_id": job.subject_id}


def enqueue(db: Session, name: str, payload: dict[str, Any] | None = None, *, run_at: dt.datetime | None = None,
            max_attempts: int = 3, schedule_name: str | None = None, commit: bool = True,
            subject_id: int | None = None) -> int:
    """Положить задачу в очередь; возвращает её номер. Фиксирует транзакцию вызывающего: так
    задача не пропадёт, если после постановки процесс упадёт. commit=False оставляет
    запись в транзакции прикладной операции."""
    job = Job(name=name, payload=dict(payload or {}), run_at=run_at or _now(), max_attempts=max_attempts,
              schedule_name=schedule_name, request_id=request_id.get(), subject_id=subject_id)
    db.add(job)
    if commit:
        db.commit()
    else:
        db.flush()
    return job.id


def claim_next(db: Session, *, now: dt.datetime | None = None, lease_seconds: int = DEFAULT_LEASE_SECONDS,
               commit: bool = True, stop_requested: Callable[[], bool] | None = None) -> Claimed | None:
    """Взять самую раннюю готовую задачу (``queued`` и ``run_at`` наступил) на срок ``lease_seconds``;
    нет готовых или запрошена остановка — None. ``commit=False`` оставляет взятие в открытой
    транзакции (для проверки замков)."""
    moment = now or _now()
    job = db.scalars(select(Job).where(Job.status == QUEUED, Job.run_at <= moment)
                     .order_by(Job.run_at, Job.id).limit(1).with_for_update(skip_locked=True)).first()
    if job is None or (stop_requested is not None and stop_requested()):
        db.rollback()
        return None
    job.status = RUNNING
    job.attempts += 1
    job.started_at = moment
    job.locked_until = moment + dt.timedelta(seconds=lease_seconds)
    taken = Claimed(job.id, job.name, dict(job.payload or {}), job.attempts, job.max_attempts,
                    job.request_id, job.subject_id)
    if commit:
        db.commit()
        trace_event("job_claimed", status=RUNNING, **_trace_fields(taken))
    else:
        db.flush()
    return taken


def _update_active_attempt(job: Claimed, moment: dt.datetime) -> Update:
    return update(Job).where(Job.id == job.id, Job.status == RUNNING,
                             Job.attempts == job.attempts, Job.locked_until >= moment)


def finish_in_transaction(db: Session, job: Claimed, *, now: dt.datetime) -> bool:
    """Отметить действующую попытку в транзакции вызывающего без фиксации и журналирования."""
    return db.scalar(_update_active_attempt(job, now).values(
        status=DONE, finished_at=now, locked_until=None).returning(Job.id)) is not None


def trace_result(job: Claimed, status: str | None) -> None:
    """Записать результат после фиксации или отката транзакции."""
    trace_event("job_finished" if status is not None else "job_result_ignored",
                status=status, **_trace_fields(job))


def finish(db: Session, job: Claimed, *, now: dt.datetime | None = None) -> bool:
    """Завершить действующую попытку. False, если воркер уже потерял захват."""
    completed = finish_in_transaction(db, job, now=now or _now())
    db.commit()
    trace_result(job, DONE if completed else None)
    return completed


def fail(db: Session, job: Claimed, error: str, *, now: dt.datetime | None = None, base_delay: int = 30,
         permanent: bool = False) -> str | None:
    """Вернуть действующую попытку в очередь с паузой или отметить отказ (permanent — без повтора).
    Возвращает новый статус или None, если воркер уже потерял захват."""
    moment = now or _now()
    change = _update_active_attempt(job, moment).values(last_error=error[:4000], locked_until=None)
    if job.attempts < job.max_attempts and not permanent:
        change = change.values(status=QUEUED, run_at=moment + dt.timedelta(seconds=retry_delay(job.attempts, base_delay)))
    else:
        change = change.values(status=FAILED, finished_at=moment)
    status = db.scalar(change.returning(Job.status))
    db.commit()
    trace_result(job, status)
    return status


def requeue_stale(db: Session, *, now: dt.datetime | None = None) -> int:
    """Вернуть задачи, которые воркер взял и не закончил (срок захвата вышел): ещё есть попытки — в
    очередь, иначе — отказ. Возвращает, сколько задач тронуто."""
    moment = now or _now()
    stale = list(db.scalars(select(Job).where(Job.status == RUNNING, Job.locked_until < moment)
                            .with_for_update(skip_locked=True)))
    events = []
    for job in stale:
        job.last_error = STALE_ERROR
        job.locked_until = None
        if job.attempts < job.max_attempts:
            job.status = QUEUED
            job.run_at = moment
        else:
            job.status = FAILED
            job.finished_at = moment
        events.append({**_trace_fields(job), "status": job.status})
    db.commit()
    for fields in events:
        trace_event("job_lease_expired", **fields)
    return len(stale)
