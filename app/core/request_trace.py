"""Идентификаторы операции для журналов приложения и воркера."""
from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
job_attempt: ContextVar[tuple[int, int] | None] = ContextVar("job_attempt", default=None)
_log = logging.getLogger("uvicorn.error")


@contextmanager
def trace_request(value: str | None) -> Iterator[None]:
    token = request_id.set(value)
    try:
        yield
    finally:
        request_id.reset(token)


@contextmanager
def trace_job(identifier: int, attempt: int, origin: str | None) -> Iterator[None]:
    token = job_attempt.set((identifier, attempt))
    try:
        with trace_request(origin):
            yield
    finally:
        job_attempt.reset(token)


def trace_event(event: str, **fields: str | int | None) -> None:
    """Строка с идентификаторами и состоянием операции, без содержимого запроса."""
    if _log.isEnabledFor(logging.INFO):
        _log.info("%s", json.dumps({"event": event, **fields}, ensure_ascii=False))
