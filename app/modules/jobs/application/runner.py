"""Исполнитель: берёт готовые задачи и вызывает их обработчики.

Обработчик получает собственную сессию. Его незавершённые записи и статус успеха
фиксируются вместе, пока попытка владеет задачей. Ошибка откатывает транзакцию,
а отдельная сессия отмечает повтор или отказ.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.core.request_trace import trace_job

from ..domain.status import DONE, FAILED, QUEUED
from ..ports.queue import WorkerSessions
from . import queue

type Handler[Context] = Callable[[Context, dict], Any]


class _LeaseLost(Exception):
    """Откатить транзакцию попытки, которая больше не владеет задачей."""


@dataclass
class Report:
    done: int = 0
    retried: int = 0
    failed: int = 0

    @property
    def ran(self) -> int:
        return self.done + self.retried + self.failed


def run_pending[Context](sessions: WorkerSessions[Context], handlers: Mapping[str, Handler[Context]], *,
                         now: Callable[[], dt.datetime] | None = None, limit: int = 100,
                         lease_seconds: int = queue.DEFAULT_LEASE_SECONDS,
                         stop_requested: Callable[[], bool] | None = None) -> Report:
    """Выполнить готовые задачи, не больше ``limit`` за раз. Задача с неизвестным именем — отказ
    без повторов. Запрос остановки проверяется перед взятием каждой задачи."""
    report = Report()
    clock = now or queue.now_moment
    for _ in range(limit):
        if stop_requested is not None and stop_requested():
            break
        with sessions.control() as control:
            job = queue.claim_next(control, now=clock(), lease_seconds=lease_seconds, stop_requested=stop_requested)
            if job is None:
                break
            handler = handlers.get(job.name)
            if handler is None:
                error = f"нет обработчика задачи «{job.name}»"
            else:
                try:
                    with trace_job(job.id, job.attempts, job.request_id), sessions.attempt() as (store, context):
                        handler(context, job.payload)
                        store.flush()
                        if not queue.finish_in_transaction(store, job, now=clock()):
                            raise _LeaseLost
                except _LeaseLost:
                    queue.trace_result(job, None)
                    continue
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                else:
                    queue.trace_result(job, DONE)
                    report.done += 1
                    continue
            status = queue.fail(control, job, error, now=clock(), permanent=handler is None)
            if status == FAILED:
                report.failed += 1
            elif status == QUEUED:
                report.retried += 1
    return report
