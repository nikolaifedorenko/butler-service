"""Общие параметры запроса изменяющих операций шахматки (§4.6)."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Query
from sqlalchemy.orm import Session

from ..application.availability import Availability

PREVIEW = Query(False, alias="preview", description="Только показать, что изменится, без сохранения")


_availability: Callable[[Session], Availability]


def set_availability(factory: Callable[[Session], Availability]) -> None:
    global _availability
    _availability = factory


def availability(db: Session) -> Availability:
    return _availability(db)
