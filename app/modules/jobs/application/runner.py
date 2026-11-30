"""Исполнитель: берёт готовые задачи и вызывает их обработчики.

Обработчик — функция ``(db, payload)``; ей дают собственную сессию, успех фиксирует запись обработчика,
исключение откатывает её и возвращает задачу в очередь с паузой (или отказывает по числу попыток).
Состояние задачи ведётся отдельной сессией: падение обработчика не теряет учёт.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.db import transaction
from app.core.request_trace import trace_job

from ..adapters.orm import FAILED, QUEUED
from . import queue

Handler = Callable[[Session, dict], Any]


@dataclass
class Report:
    done: int = 0
    retried: int = 0
    failed: int = 0

    @property
    def ran(self) -> int:
        return self.done + self.retried + self.failed


def run_pending(session_factory: Callable[[], Session], handlers: Mapping[str, Handler], *,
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
        with session_factory() as control:
            job = queue.claim_next(control, now=clock(), lease_seconds=lease_seconds, stop_requested=stop_requested)
            if job is None:
                break
            handler = handlers.get(job.name)
            if handler is None:
                error: str | None = f"нет обработчика задачи «{job.name}»"
            else:
                with trace_job(job.id, job.attempts, job.request_id):
                    error = _run(session_factory, handler, job.payload)
            if error is None:
                if queue.finish(control, job, now=clock()):
                    report.done += 1
                continue
            status = queue.fail(control, job, error, now=clock(), permanent=handler is None)
            if status == FAILED:
                report.failed += 1
            elif status == QUEUED:
                report.retried += 1
    return report


def _run(session_factory: Callable[[], Session], handler: Handler, payload: dict) -> str | None:
    """Вызвать обработчик в своей сессии; текст ошибки или None."""
    with session_factory() as db:
        try:
            with transaction(db):                        # успех фиксирует записи обработчика, ошибка откатывает
                handler(db, payload)
        except Exception as exc:                         # обработчик не должен ронять воркер
            return f"{type(exc).__name__}: {exc}"
    return None
