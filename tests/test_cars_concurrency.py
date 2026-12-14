"""Кары при параллельных запросах.

Два телефона жмут «Взять» на одном каре: оба прочитали «свободен» до коммита соседа.
Раньше оба запроса проходили (две записи «take», держатель — последний). Демо-данные
общие на прогон — состояние каров восстанавливаем, журнал истории не трогаем.
"""
from __future__ import annotations

from contextlib import contextmanager

import pytest
from sqlalchemy import select

_STATE = ("status", "holder_user_id", "holder_name", "has_key", "on_charge", "last_taken_at")


@contextmanager
def _restore(SessionLocal, *car_ids):
    from app.modules.cars.adapters.orm import Car

    with SessionLocal() as s:
        saved = {cid: {f: getattr(s.get(Car, cid), f) for f in _STATE} for cid in car_ids}
    try:
        yield
    finally:
        with SessionLocal() as s:
            for cid, fields in saved.items():
                for f, v in fields.items():
                    setattr(s.get(Car, cid), f, v)
            s.commit()


def _free_cars_and_users(db, n_cars):
    from app.core.auth import Principal
    from app.core.identity import User
    from app.modules.cars.adapters.orm import Car
    from app.modules.people.adapters.orm import Employee

    cars = db.scalars(select(Car).where(Car.status == "free", Car.assigned_to.is_(None))
                      .order_by(Car.id)).all()[:n_cars]
    busy = set(db.scalars(select(Car.holder_user_id).where(Car.holder_user_id.is_not(None))))
    users = [u for u in db.scalars(select(User).where(User.employee_id.is_not(None),
                                                      User.role == "employee").order_by(User.id))
             if u.id not in busy][:2]
    assert len(cars) == n_cars and len(users) == 2, "в демо-данных нет свободных каров/сотрудников"
    return [c.id for c in cars], [u.id for u in users], Principal, User, Employee


def test_two_takes_of_one_car_second_gets_conflict(app_stack, db):
    from app.modules.cars.adapters.orm import Car, CarHistory
    from app.modules.cars.adapters.store import SqlCarStore
    from app.modules.cars.application.cars import CarConflict, take_car

    SessionLocal = app_stack["SessionLocal"]
    (car_id,), (uid1, uid2), Principal, User, Employee = _free_cars_and_users(db, 1)
    takes_before = len(db.scalars(select(CarHistory).where(
        CarHistory.car_id == car_id, CarHistory.action == "take")).all())

    with _restore(SessionLocal, car_id):
        s1, s2 = SessionLocal(), SessionLocal()
        try:
            u1, u2 = s1.get(User, uid1), s2.get(User, uid2)
            p1 = Principal(u1, s1.get(Employee, u1.employee_id))
            p2 = Principal(u2, s2.get(Employee, u2.employee_id))
            c1, c2 = s1.get(Car, car_id), s2.get(Car, car_id)
            assert c1.status == c2.status == "free"          # оба прочитали до коммита соседа
            take_car(SqlCarStore(s1), p1, car_id)                         # операция сама фиксирует транзакцию
            with pytest.raises(CarConflict) as exc:
                take_car(SqlCarStore(s2), p2, car_id)                     # s2 всё ещё видит кар свободным
            assert exc.value.status_code == 409
        finally:
            s1.close()
            s2.close()

        with SessionLocal() as s:
            car = s.get(Car, car_id)
            assert car.holder_user_id == uid1
            takes = s.scalars(select(CarHistory).where(
                CarHistory.car_id == car_id, CarHistory.action == "take")).all()
            assert len(takes) == takes_before + 1


def test_second_car_for_same_holder_is_rejected_by_index(app_stack, db):
    """Проверка «у вас уже есть кар» читает базу; параллельный запрос мог дать человеку
    второй кар между проверкой и записью — это ловит частичный unique-индекс."""
    from app.modules.cars.adapters.orm import Car
    from app.modules.cars.adapters.store import SqlCarStore
    from app.modules.cars.application.cars import CarConflict, add_history

    SessionLocal = app_stack["SessionLocal"]
    (a, b), (uid, _), *_ = _free_cars_and_users(db, 2)
    with _restore(SessionLocal, a, b):
        with SessionLocal() as s:
            s.get(Car, a).holder_user_id = uid
            s.commit()
        with SessionLocal() as s:
            car = s.get(Car, b)
            car.holder_user_id = uid
            with pytest.raises(CarConflict):
                add_history(SqlCarStore(s), car, "give", None)
            s.rollback()


def test_second_car_for_same_assignee_is_rejected_by_index(app_stack, db):
    """Закрепление: assign_employee проверяет «уже закреплён» чтением, параллельный запрос
    мог закрепить за человеком второй кар между проверкой и записью — ловит индекс."""
    from app.modules.cars.adapters.orm import Car
    from app.modules.cars.adapters.store import SqlCarStore
    from app.modules.cars.application.cars import CarConflict, add_history

    SessionLocal = app_stack["SessionLocal"]
    (a, b), (uid, _), _p, User, _e = _free_cars_and_users(db, 2)
    emp_id = db.get(User, uid).employee_id
    with SessionLocal() as s:
        saved = {cid: s.get(Car, cid).assigned_to for cid in (a, b)}
    try:
        with SessionLocal() as s:
            s.get(Car, a).assigned_to = emp_id
            s.commit()
        with SessionLocal() as s:
            car = s.get(Car, b)
            car.assigned_to = emp_id
            with pytest.raises(CarConflict) as exc:
                add_history(SqlCarStore(s), car, "assign", None)
            s.rollback()
            assert exc.value.status_code == 409
            assert "закреплён" in str(exc.value)
    finally:
        with SessionLocal() as s:
            for cid, v in saved.items():
                s.get(Car, cid).assigned_to = v
            s.commit()


@pytest.mark.parametrize(("first", "second", "error"), [
    ("handover", "return", "Возврат отмечает сотрудник"),
    ("return", "handover", "Передать можно занятый кар"),
], ids=["handover-first", "return-first"])
def test_handover_and_return_recheck_after_waiting(app_stack, db, first, second, error):
    """Держатель одновременно передаёт и возвращает кар. Допустима только первая операция."""
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from time import monotonic, sleep
    from uuid import uuid4

    from sqlalchemy import delete, text

    from app.core.audit import AuditLog
    from app.core.db import transaction
    from app.modules.cars.adapters.orm import Car, CarHistory
    from app.modules.cars.adapters.store import SqlCarStore
    from app.modules.cars.application import cars

    _, (owner, recipient), Principal, User, Employee = _free_cars_and_users(db, 0)
    employee_id = db.get(User, recipient).employee_id
    car = Car(number="Т" + uuid4().hex[:12], status="busy", holder_user_id=owner, holder_name="Держатель", has_key=True)
    db.add(car)
    db.commit()
    cid = car.id
    started = Queue()

    def perform(session, action):
        user = session.get(User, owner)
        actor = Principal(user, session.get(Employee, user.employee_id))
        store = SqlCarStore(session)
        if action == "handover":
            return cars.handover_car(store, actor, cid, employee_id=employee_id, name="")
        return cars.return_car(store, actor, cid, by_employee_id=None, by_name="", location="", charge="half",
                               canopy=True, condition="ok", trash=False, clean=True, on_charge=False,
                               key_returned=None, comment="", photo_refs=[])

    def competing_request():
        with app_stack["SessionLocal"]() as session:
            session.execute(text("SET LOCAL statement_timeout = '15s'"))
            # Сессия уже видела прежнего держателя. После ожидания требуется перечитать строку.
            previous = session.get(Car, cid)
            assert previous.holder_user_id == owner
            started.put(session.scalar(text("SELECT pg_backend_pid()")))
            return perform(session, second)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction(db):
                result = perform(db, first)
                pending = pool.submit(competing_request)
                pid = started.get(timeout=5)
                deadline = monotonic() + 5
                blocked = text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))")
                while not db.scalar(blocked, {"pid": pid}):
                    assert not pending.done() and monotonic() < deadline, "Второй запрос не дождался блокировки"
                    sleep(0.01)
            with pytest.raises(cars.CarOpError, match=error):
                pending.result(timeout=10)

        db.refresh(car)
        expected = ("busy", recipient) if first == "handover" else ("free", None)
        assert (result["status"], result["holder_user_id"]) == expected
        assert (car.status, car.holder_user_id) == expected
        assert list(db.scalars(select(CarHistory.action).where(CarHistory.car_id == cid))) == [first]
        assert list(db.scalars(select(AuditLog.action).where(AuditLog.target == f"car:{cid}"))) == [f"car_{first}"]
    finally:
        db.rollback()
        db.execute(delete(CarHistory).where(CarHistory.car_id == cid))
        db.execute(delete(Car).where(Car.id == cid))
        db.commit()
