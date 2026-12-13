"""Очередь: положить задачу, взять следующую, отметить результат, вернуть зависшие.

Взятие — ``SELECT … FOR UPDATE SKIP LOCKED``: несколько воркеров не берут одну задачу и не ждут
друг друга. Постановка и взятие по умолчанию фиксируются сразу. С ``commit=False``
транзакцией управляет вызывающая операция.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

from app.core.request_trace import request_id, trace_event
from app.core.time import now as _now

from ..domain.retry import retry_delay
from ..domain.status import DONE, FAILED, QUEUED, RUNNING
from ..ports.queue import Claimed, Expired, JobWriter, NewJob, QueueStore

now_moment = _now                     # текущий момент; подменяется в тестах
DEFAULT_LEASE_SECONDS = 900
STALE_ERROR = "воркер не завершил задачу в срок (процесс прерван?)"


def _trace_fields(job: Expired | Claimed) -> dict[str, int | str | None]:
    return {"job_id": job.id, "job_name": job.name, "attempt": job.attempts,
            "request_id": job.request_id, "subject_id": job.subject_id}


def enqueue(store: JobWriter, name: str, payload: dict[str, Any] | None = None, *, run_at: dt.datetime | None = None,
            max_attempts: int = 3, schedule_name: str | None = None, commit: bool = True,
            subject_id: int | None = None) -> int:
    """Вернуть номер задачи. По умолчанию постановка выполняется в транзакции очереди.
    При commit=False запись остаётся в транзакции вызывающей операции."""
    job = NewJob(name=name, payload=dict(payload or {}), run_at=run_at or _now(), max_attempts=max_attempts,
                 schedule_name=schedule_name, request_id=request_id.get(), subject_id=subject_id)
    with store.transaction() if commit else nullcontext():
        return store.add(job)


class _NoClaim(Exception):
    """Освободить блокировку без фиксации при остановке или пустой очереди."""


def claim_next(store: QueueStore, *, now: dt.datetime | None = None, lease_seconds: int = DEFAULT_LEASE_SECONDS,
               commit: bool = True, stop_requested: Callable[[], bool] | None = None) -> Claimed | None:
    """Взять самую раннюю готовую задачу (``queued`` и ``run_at`` наступил) на срок ``lease_seconds``;
    нет готовых или запрошена остановка — None и откат. При ``commit=False`` успешное взятие
    сохраняет блокировку до завершения транзакции вызывающим кодом."""
    moment = now or _now()
    try:
        with store.transaction() if commit else nullcontext():
            if not store.lock_next(moment) or (stop_requested is not None and stop_requested()):
                raise _NoClaim
            taken = store.start_locked(moment, moment + dt.timedelta(seconds=lease_seconds))
            if not commit:
                store.flush()
    except _NoClaim:
        if not commit:
            # При пробном захвате без своей транзакции освобождаем блокировки явно.
            store.rollback()
        return None
    if commit:
        trace_event("job_claimed", status=RUNNING, **_trace_fields(taken))
    return taken


def finish_in_transaction(store: QueueStore, job: Claimed, *, now: dt.datetime) -> bool:
    """Отметить действующую попытку в транзакции вызывающего без фиксации и журналирования."""
    return store.finish_active(job, now)


def trace_result(job: Claimed, status: str | None) -> None:
    """Записать результат после фиксации или отката транзакции."""
    trace_event("job_finished" if status is not None else "job_result_ignored",
                status=status, **_trace_fields(job))


def finish(store: QueueStore, job: Claimed, *, now: dt.datetime | None = None) -> bool:
    """Завершить действующую попытку. False, если воркер уже потерял захват."""
    with store.transaction():
        completed = finish_in_transaction(store, job, now=now or _now())
    trace_result(job, DONE if completed else None)
    return completed


def fail(store: QueueStore, job: Claimed, error: str, *, now: dt.datetime | None = None, base_delay: int = 30,
         permanent: bool = False) -> str | None:
    """Вернуть действующую попытку в очередь с паузой или отметить отказ (permanent — без повтора).
    Возвращает новый статус или None, если воркер уже потерял захват."""
    moment = now or _now()
    retry_at = None
    if job.attempts < job.max_attempts and not permanent:
        retry_at = moment + dt.timedelta(seconds=retry_delay(job.attempts, base_delay))
    with store.transaction():
        status = store.fail_active(job, moment, error[:4000], retry_at)
    trace_result(job, status)
    return status


def requeue_stale(store: QueueStore, *, now: dt.datetime | None = None) -> int:
    """Вернуть задачи, которые воркер взял и не закончил (срок захвата вышел): ещё есть попытки — в
    очередь, иначе — отказ. Возвращает, сколько задач тронуто."""
    moment = now or _now()
    with store.transaction():
        stale = store.lock_expired(moment)
        events = []
        for job in stale:
            status = QUEUED if job.attempts < job.max_attempts else FAILED
            store.recover(job.id, status, moment, STALE_ERROR)
            events.append({**_trace_fields(job), "status": status})
    for fields in events:
        trace_event("job_lease_expired", **fields)
    return len(stale)
