"""Контракты хранилища электрокаров. Изменяемые записи живут в транзакции вызывающего сценария."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from app.core.media_types import UploadRef
from app.core.principal import Principal


class Car(Protocol):
    id: int
    number: str
    status: str
    location: str
    charge: str
    on_charge: bool
    canopy: bool
    condition: str
    trash: bool
    clean: bool
    has_key: bool
    holder_user_id: int | None
    holder_name: str
    assigned_to: int | None
    note: str
    last_checked_at: dt.datetime | None
    last_taken_at: dt.datetime | None
    active: bool

    @property
    def assigned_name(self) -> str: ...


class CarLocation(Protocol):
    id: int
    name: str
    sort_order: int
    active: bool
    builtin: bool


class CarHistory(Protocol):
    id: int
    ts: dt.datetime
    action: str
    actor_name: str
    person: str
    with_key: bool | None
    location: str
    details: dict


class CarNightCheck(Protocol):
    id: int
    report_id: int
    car_id: int
    car_number: str
    checker_user_id: int | None
    checker_name: str
    checked_at: dt.datetime
    found: bool
    location: str
    found_location: str
    moved: bool
    canopy: bool
    charge: str
    on_charge: bool
    condition: str
    trash: bool
    clean: bool
    comment: str


class NightReport(Protocol):
    id: int
    status: str
    cars_step_done: bool


@dataclass(frozen=True)
class Person:
    id: int
    display_name: str
    user_id: int | None = None


class AssignmentConflict(Exception):
    """У сотрудника уже есть закреплённый кар."""


class HolderConflict(Exception):
    """Сотрудник уже держит другой кар."""


class CarAssignments(Protocol):
    def assigned_to(self, employee_id: int) -> Iterable[Car]: ...
    def assignments(self, employee_ids: list[int]) -> Iterable[Car]: ...


class CarStore(CarAssignments, Protocol):
    """Адаптер сохраняет изменения загруженных записей вместе с историей без своего commit."""

    def transaction(self) -> AbstractContextManager[None]: ...
    def permissions(self, principal: Principal) -> set[str]: ...
    def has_perm(self, principal: Principal, key: str) -> bool: ...
    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None: ...
    def photos(self, kind: str, ids: list[int]) -> dict[int, list[dict]]: ...
    def save_photo(self, kind: str, ref_id: int, ref: UploadRef, principal: Principal) -> None: ...

    def car(self, car_id: int) -> Car | None: ...
    def by_number(self, number: str) -> Car | None: ...
    def create_car(self, number: str, location: str) -> Car: ...
    def held_by(self, user_id: int, exclude: int | None) -> Car | None: ...
    def free_assigned(self, employee_id: int) -> Car | None: ...
    def first_free(self) -> Car | None: ...
    def claim(self, car_id: int, expected_status: str) -> bool: ...
    def person(self, employee_id: int) -> Person | None: ...
    def assignee(self, employee_id: int) -> Person | None: ...
    def other_assignment(self, employee_id: int, car_id: int) -> Car | None: ...
    def listed(self, include_inactive: bool = False) -> Iterable[tuple[Car, str]]: ...
    def has_handover(self, car_id: int) -> bool: ...
    def history(self, car_id: int, limit: int) -> list[CarHistory]: ...
    def append_history(self, car_id: int, *, ts: dt.datetime, action: str, actor_user_id: int | None,
                       actor_name: str, person: str, with_key: bool | None, location: str, details: dict) -> CarHistory: ...

    def locations(self) -> Iterable[CarLocation]: ...
    def location(self, loc_id: int) -> CarLocation | None: ...
    def location_by_name(self, name: str) -> CarLocation | None: ...
    def create_location(self, name: str) -> CarLocation: ...
    def delete_location(self, location: CarLocation) -> None: ...
    def cars_at(self, location: str) -> Iterable[Car]: ...
    def active_at(self, location: str) -> Car | None: ...

    def lock_car(self, car_id: int) -> Car | None: ...
    def night_checks(self, report_id: int) -> Iterable[CarNightCheck]: ...
    def check_for_update(self, report_id: int, car_id: int, number: str) -> CarNightCheck: ...
    def report_checks(self, report_id: int) -> list[tuple[CarNightCheck, dt.datetime | None]]: ...
    def check_by_id(self, check_id: int) -> CarNightCheck | None: ...
    def flush(self) -> None: ...
