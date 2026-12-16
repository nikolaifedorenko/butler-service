"""Запросы парка в сессии вызывающей операции. Границу транзакции определяет сценарий."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from contextlib import AbstractContextManager

from sqlalchemy import Select, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, load_only

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import affected_rows, plain_json, transaction
from app.core.media import photos_of, save_photo_ref
from app.core.media_types import UploadRef
from app.core.permissions import has_perm, principal_permissions
from app.modules.people.models import Employee

from ..ports import store
from .orm import Car, CarHistory, CarLocation, CarNightCheck


class SqlCarStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self.db, principal)

    def has_perm(self, principal: Principal, key: str) -> bool:
        return has_perm(self.db, principal, key)

    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None:
        audit(self.db, principal, action, target, payload)

    def photos(self, kind: str, ids: list[int]) -> dict[int, list[dict]]:
        return photos_of(self.db, kind, ids)

    def save_photo(self, kind: str, ref_id: int, ref: UploadRef, principal: Principal) -> None:
        save_photo_ref(self.db, kind=kind, ref_id=ref_id, ref=ref,
                       user_id=principal.user.id, user_name=principal.actor_label)

    def car(self, car_id: int) -> Car | None:
        return self.db.get(Car, car_id)

    def lock_car(self, car_id: int) -> Car | None:
        return self.db.get(Car, car_id, populate_existing=True, with_for_update={"key_share": True})

    def by_number(self, number: str) -> Car | None:
        return self.db.scalar(select(Car).where(Car.number == number))

    def create_car(self, number: str, location: str) -> Car:
        car = Car(number=number, location=location, status="free")
        self.db.add(car)
        self.db.flush()
        return car

    def held_by(self, user_id: int, exclude: int | None) -> Car | None:
        q = select(Car).where(Car.holder_user_id == user_id)
        if exclude:
            q = q.where(Car.id != exclude)
        return self.db.scalar(q)

    def free_assigned(self, employee_id: int) -> Car | None:
        return self.db.scalar(select(Car).where(Car.assigned_to == employee_id,
                                                Car.status == "free", Car.active.is_(True)))

    def first_free(self) -> Car | None:
        return self.db.scalar(select(Car).where(Car.status == "free", Car.active.is_(True)).order_by(Car.number))

    def claim(self, car_id: int, expected_status: str) -> bool:
        claimed = self.db.execute(update(Car).where(Car.id == car_id, Car.status == expected_status)
                                  .values(status="busy").execution_options(synchronize_session=False))
        return affected_rows(claimed) == 1

    def person(self, employee_id: int) -> store.Person | None:
        emp = self.db.get(Employee, employee_id)
        if emp is None:
            return None
        return store.Person(emp.id, emp.display_name, emp.user.id if emp.user else None)

    def assignee(self, employee_id: int) -> store.Person | None:
        emp = self.db.get(Employee, employee_id)
        return store.Person(emp.id, emp.display_name) if emp else None

    def other_assignment(self, employee_id: int, car_id: int) -> Car | None:
        return self.db.scalar(select(Car).where(Car.assigned_to == employee_id, Car.id != car_id))

    def assigned_to(self, employee_id: int) -> Iterable[Car]:
        return self.db.scalars(select(Car).where(Car.assigned_to == employee_id))

    def assignments(self, employee_ids: list[int]) -> Iterable[Car]:
        return self.db.scalars(select(Car).where(Car.assigned_to.in_(employee_ids)))

    def listed(self, include_inactive: bool = False) -> Iterable[tuple[Car, str]]:
        query = (select(Car, Employee).outerjoin(Employee, Employee.id == Car.assigned_to)
                 .options(load_only(Employee.short_name, Employee.full_name)).order_by(Car.number))
        if not include_inactive:
            query = query.where(Car.active.is_(True))
        for car, employee in self.db.execute(query):
            yield car, employee.display_name if employee else ""

    def has_handover(self, car_id: int) -> bool:
        return bool(self.db.scalar(select(CarHistory).where(
            CarHistory.car_id == car_id, CarHistory.action == "handover")
            .order_by(CarHistory.id.desc()).limit(1)))

    def history(self, car_id: int, limit: int) -> list[store.CarHistory]:
        return list(self.db.scalars(select(CarHistory).where(CarHistory.car_id == car_id)
                                    .order_by(CarHistory.id.desc()).limit(limit)))

    def append_history(self, car_id: int, *, ts: dt.datetime, action: str, actor_user_id: int | None,
                       actor_name: str, person: str, with_key: bool | None, location: str, details: dict) -> CarHistory:
        rec = CarHistory(car_id=car_id, ts=ts, action=action, actor_user_id=actor_user_id,
                         actor_name=actor_name, person=person, with_key=with_key, location=location,
                         details=plain_json(details))
        self.db.add(rec)
        try:
            self.db.flush()
        except IntegrityError as exc:
            if "assigned_to" in str(exc.orig):
                raise store.AssignmentConflict from exc
            if "holder_user_id" in str(exc.orig):
                raise store.HolderConflict from exc
            raise
        return rec

    def locations(self) -> Iterable[CarLocation]:
        return self.db.scalars(select(CarLocation).order_by(CarLocation.sort_order, CarLocation.id))

    def location(self, loc_id: int) -> CarLocation | None:
        return self.db.get(CarLocation, loc_id)

    def location_by_name(self, name: str) -> CarLocation | None:
        return self.db.scalar(select(CarLocation).where(CarLocation.name == name))

    def create_location(self, name: str) -> CarLocation:
        loc = CarLocation(name=name)
        self.db.add(loc)
        self.db.flush()
        return loc

    def delete_location(self, location: store.CarLocation) -> None:
        self.db.delete(location)

    def cars_at(self, location: str) -> Iterable[Car]:
        return self.db.scalars(select(Car).where(Car.location == location))

    def active_at(self, location: str) -> Car | None:
        return self.db.scalar(select(Car).where(Car.active.is_(True), Car.location == location))

    def night_checks(self, report_id: int) -> Iterable[CarNightCheck]:
        return self.db.scalars(_night_checks(report_id))

    def check_for_update(self, report_id: int, car_id: int, number: str) -> CarNightCheck:
        check = self.db.scalar(_night_checks(report_id).where(CarNightCheck.car_id == car_id)
                               .limit(1).execution_options(populate_existing=True))
        if check is None:
            check = CarNightCheck(report_id=report_id, car_id=car_id, car_number=number)
            self.db.add(check)
        return check

    def report_checks(self, report_id: int) -> list[tuple[store.CarNightCheck, dt.datetime | None]]:
        rows = self.db.execute(select(CarNightCheck, Car.last_taken_at)
                               .outerjoin(Car, Car.id == CarNightCheck.car_id)
                               .where(CarNightCheck.report_id == report_id)
                               .order_by(CarNightCheck.checked_at, CarNightCheck.id))
        return [(check, taken) for check, taken in rows]

    def check_by_id(self, check_id: int) -> CarNightCheck | None:
        return self.db.get(CarNightCheck, check_id)

    def flush(self) -> None:
        self.db.flush()


def _night_checks(report_id: int) -> Select[CarNightCheck]:
    # У старых отчётов могут быть дубли. Текущая отметка — последняя по времени и id.
    return (select(CarNightCheck).where(CarNightCheck.report_id == report_id)
            .order_by(CarNightCheck.checked_at.desc(), CarNightCheck.id.desc()))
