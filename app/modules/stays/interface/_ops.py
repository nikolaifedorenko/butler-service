"""Общие параметры запроса изменяющих операций шахматки (§4.6)."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Query
from sqlalchemy.orm import Session

from ..application.availability import Availability
from ..application.coverage import Resources
from ..ports.duty import DutyPort
from ..ports.edit_lease import EditLeaseStore
from ..ports.reservation_groups import GroupStore
from ..ports.reservation_status import StatusRosterStore
from ..ports.reservations import Reservation

duty: Callable[[Session], DutyPort]
leases: Callable[[Session], EditLeaseStore]
groups: Callable[[Session], GroupStore[Reservation]]
roster: Callable[[Session], StatusRosterStore]

PREVIEW = Query(False, alias="preview", description="Только показать, что изменится, без сохранения")


_availability: Callable[[Session], Availability]


def set_availability(factory: Callable[[Session], Availability]) -> None:
    global _availability
    _availability = factory


def availability(db: Session) -> Availability:
    return _availability(db)


_coverage: Callable[[Session], Resources]


def set_coverage(factory: Callable[[Session], Resources]) -> None:
    global _coverage
    _coverage = factory


def coverage(db: Session) -> Resources:
    return _coverage(db)
