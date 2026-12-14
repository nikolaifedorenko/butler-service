"""Ветви операций с электрокарами: отказы правил, выдача, закрепление, места парковки,
гарды ночного обхода. Синтетические кары/сотрудники удаляются за собой; отказы
транзакционных операций откатываются сами."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.core.auth import Principal
from app.core.errors import Forbidden, NotFound
from app.core.identity import User
from app.modules.cars.adapters.orm import Car, CarHistory, CarLocation
from app.modules.cars.adapters.store import SqlCarStore
from app.modules.cars.application import cars
from app.modules.people.application import Employee


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


@pytest.fixture()
def ivanov(db) -> Principal:
    user = db.scalar(select(User).where(User.username == "ivanov"))
    return Principal(user, db.get(Employee, user.employee_id))


def _car(db, status: str = "free", **kw) -> Car:
    car = Car(number="Т" + uuid.uuid4().hex[:8].upper(), status=status, **kw)
    db.add(car)
    db.commit()
    return car


def _employee(db, name: str = "Тестовый Внешний") -> Employee:
    emp = Employee(full_name=name)
    db.add(emp)
    db.commit()
    return emp


def _user(db, employee: Employee | None = None) -> User:
    """Синтетический пользователь: у демо-пользователей в парке уже есть свои кары,
    а индекс «один держатель — один кар» не даст держать второй."""
    user = User(username="t" + uuid.uuid4().hex[:10], password_hash="x", role="employee",
                employee_id=employee.id if employee else None)
    db.add(user)
    db.commit()
    return user


def _drop(db, *objs) -> None:
    db.rollback()
    car_ids = [o.id for o in objs if isinstance(o, Car)]
    if car_ids:
        db.execute(delete(CarHistory).where(CarHistory.car_id.in_(car_ids)))
    for o in objs:
        db.execute(delete(type(o)).where(type(o).id == o.id))
    db.commit()


# ── мелкие помощники ─────────────────────────────────────────────────────────

def test_get_car_not_found(db):
    with pytest.raises(cars.CarOpError, match="Кар не найден"):
        cars.get_car(SqlCarStore(db), 10 ** 9)


def test_held_by_without_user(db):
    assert cars._held_by(SqlCarStore(db), None) is None


def test_find_free_car_unknown_employee_and_assigned_first(db):
    assert cars.find_free_car(SqlCarStore(db), 10 ** 9) is None
    emp = _employee(db)
    car = _car(db, assigned_to=emp.id)
    try:
        assert cars.find_free_car(SqlCarStore(db), emp.id).id == car.id       # сначала закреплённый
    finally:
        _drop(db, car, emp)


def test_resolve_person_paths(db):
    emp = _employee(db)
    try:
        uid, label = cars.resolve_person(SqlCarStore(db), employee_id=emp.id, name="")
        assert uid is None and label == emp.display_name          # без учётной записи — uid нет
        with pytest.raises(cars.CarOpError, match="Сотрудник не найден"):
            cars.resolve_person(SqlCarStore(db), employee_id=10 ** 9, name="")
        with pytest.raises(cars.CarOpError, match="Укажите сотрудника"):
            cars.resolve_person(SqlCarStore(db), employee_id=None, name="   ")
    finally:
        _drop(db, emp)


def test_car_dict_assigned_name_and_extra(db):
    emp = _employee(db)
    car = _car(db, assigned_to=emp.id)
    try:
        data = cars.car_dict(db.get(Car, car.id), extra={"zz": 1})
        assert data["assigned_name"] == emp.display_name and data["zz"] == 1
        db.expunge(car)
        assert cars.car_dict(car)["assigned_name"] == ""
    finally:
        _drop(db, car, emp)


def test_add_history_reraises_unknown_integrity_error(db, admin):
    car = _car(db)
    try:
        with pytest.MonkeyPatch.context() as m:
            def flaky(*_a, **_k):
                raise IntegrityError("INSERT", {}, Exception("uq_something_else"))

            m.setattr(db, "flush", flaky)
            with pytest.raises(IntegrityError):
                cars.add_history(SqlCarStore(db), car, "status", admin)
    finally:
        _drop(db, car)


# ── взять кар ────────────────────────────────────────────────────────────────

def test_take_car_status_refusals(db, admin):
    maintenance = _car(db, status="maintenance")
    disabled = _car(db, status="disabled")
    busy = _car(db, status="busy", holder_name="Кто-то")
    try:
        with pytest.raises(cars.CarOpError, match="на обслуживании"):
            cars.take_car(SqlCarStore(db), admin, maintenance.id)
        with pytest.raises(cars.CarOpError, match="отключён"):
            cars.take_car(SqlCarStore(db), admin, disabled.id)
        with pytest.raises(cars.CarOpError, match="Кто-то"):
            cars.take_car(SqlCarStore(db), admin, busy.id)
    finally:
        _drop(db, maintenance, disabled, busy)


def test_take_car_assigned_to_other_needs_ack(db, admin):
    emp = _employee(db)
    car = _car(db, assigned_to=emp.id)
    try:
        with pytest.raises(cars.CarInterceptAssigned, match="Всё равно взять") as refused:
            cars.take_car(SqlCarStore(db), admin, car.id)
        assert refused.value.detail == {"interception": True, "message": refused.value.message}
        out = cars.take_car(SqlCarStore(db), admin, car.id, ack_assigned=True)
        assert out["status"] == "busy"
        last = db.scalar(select(CarHistory).where(CarHistory.car_id == car.id)
                         .order_by(CarHistory.id.desc()))
        assert last.details["taken_despite_assigned"] == emp.display_name
    finally:
        _drop(db, car, emp)


# ── передать / выдать ────────────────────────────────────────────────────────

def test_handover_refusals(db, admin, ivanov):
    holder = _user(db)
    free = _car(db)
    foreign = _car(db, status="busy", holder_user_id=holder.id, holder_name="Держатель")
    mine = _car(db, status="busy", holder_user_id=None, holder_name="Внешний")
    receiver_emp = _employee(db)
    receiver_user = _user(db, receiver_emp)
    receiver_car = _car(db, status="busy", holder_user_id=receiver_user.id, holder_name="Получатель")
    ok_emp = _employee(db)
    ok_user = _user(db, ok_emp)
    try:
        with pytest.raises(cars.CarOpError, match="Передать можно занятый"):
            cars.handover_car(SqlCarStore(db), admin, free.id, employee_id=None, name="Кому-то")
        with pytest.raises(cars.CarOpError, match="у которого он сейчас"):
            cars.handover_car(SqlCarStore(db), ivanov, foreign.id, employee_id=None, name="Кому-то")
        with pytest.raises(cars.CarOpError, match="уже за этим сотрудником"):
            cars.handover_car(SqlCarStore(db), admin, mine.id, employee_id=None, name="Кому-то")
        with pytest.raises(cars.CarOpError, match="уже есть кар"):
            cars.handover_car(SqlCarStore(db), admin, foreign.id, employee_id=receiver_emp.id, name="")
        out = cars.handover_car(SqlCarStore(db), admin, foreign.id, employee_id=ok_emp.id, name="")
        assert out["holder_name"] == ok_emp.display_name and out["status"] == "busy"
    finally:
        _drop(db, free, foreign, mine, receiver_car, ok_user, ok_emp,
              receiver_user, receiver_emp, holder)


def test_give_car_to_employee_and_external(db, admin):
    holder_emp = _employee(db)
    holder_user = _user(db, holder_emp)
    ok_emp = _employee(db)
    ok_user = _user(db, ok_emp)
    car = _car(db)
    car2 = _car(db)
    other = _car(db, status="busy", holder_user_id=holder_user.id, holder_name="Держатель")
    try:
        with pytest.raises(cars.CarOpError, match="уже есть кар"):
            cars.give_car(SqlCarStore(db), admin, car.id, employee_id=holder_emp.id, name="")
        out = cars.give_car(SqlCarStore(db), admin, car2.id, employee_id=ok_emp.id, name="")
        assert out["status"] == "busy" and out["holder_user_id"] == ok_user.id
        out = cars.give_car(SqlCarStore(db), admin, car.id, employee_id=None, name="Внешний Человек")
        assert out["status"] == "busy" and out["holder_name"] == "Внешний Человек"
    finally:
        _drop(db, car, car2, other, ok_user, ok_emp, holder_user, holder_emp)


def test_give_car_status_refusals(db, admin):
    maintenance = _car(db, status="maintenance")
    disabled = _car(db, status="disabled")
    try:
        with pytest.raises(cars.CarOpError, match="на обслуживании"):
            cars.give_car(SqlCarStore(db), admin, maintenance.id, employee_id=None, name="Внешний")
        with pytest.raises(cars.CarOpError, match="отключён"):
            cars.give_car(SqlCarStore(db), admin, disabled.id, employee_id=None, name="Внешний")
    finally:
        _drop(db, maintenance, disabled)


# ── возврат ──────────────────────────────────────────────────────────────────

def _return(db, principal, car, **over):
    kw = {"by_employee_id": None, "by_name": "", "location": "", "charge": "half",
          "canopy": True, "condition": "ok", "trash": False, "clean": True,
          "on_charge": False, "key_returned": None, "comment": "", "photo_refs": []}
    return cars.return_car(SqlCarStore(db), principal, car.id, **{**kw, **over})


def test_return_by_someone_else_requires_issue_perm(db, ivanov):
    car = _car(db, status="busy", holder_name="Внешний")
    try:
        with pytest.raises(Forbidden, match="правом выдачи"):
            _return(db, ivanov, car, by_name="Другой Человек")
    finally:
        _drop(db, car)


def test_return_for_another_checks_permission_before_reporting_missing_car(db, ivanov):
    missing = SimpleNamespace(id=10**9)
    with pytest.raises(Forbidden, match="правом выдачи"):
        _return(db, ivanov, missing, by_name="Другой Человек")
    with pytest.raises(cars.CarOpError, match="Кар не найден"):
        _return(db, ivanov, missing)


def test_return_of_foreign_car_requires_override(db, ivanov):
    holder = _user(db)
    car = _car(db, status="busy", holder_user_id=holder.id, holder_name="Держатель")
    try:
        with pytest.raises(cars.CarOpError, match="который брал кар"):
            _return(db, ivanov, car)
    finally:
        _drop(db, car, holder)


def test_return_of_external_car_by_anyone(db, ivanov):
    car = _car(db, status="busy", holder_user_id=None, holder_name="Внешний", has_key=True)
    try:
        out = _return(db, ivanov, car, key_returned=False)
        assert out["status"] == "free" and out["holder_name"] == ""
        assert out["has_key"] is True                            # ключ не вернули — у держателя
    finally:
        _drop(db, car)


def test_return_with_bad_photo_is_rejected(db, ivanov, monkeypatch):
    car = _car(db, status="busy", holder_user_id=None, holder_name="Внешний")
    monkeypatch.setattr(SqlCarStore, "save_photo",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("файл не изображение")))
    try:
        with pytest.raises(cars.CarOpError, match="не изображение"):
            _return(db, ivanov, car, photo_refs=[SimpleNamespace()])
        # История уже прошла flush к моменту записи фото. Откат должен затронуть обе таблицы.
        db.refresh(car)
        assert (car.status, car.holder_name) == ("busy", "Внешний")
        assert db.scalar(select(CarHistory.id).where(CarHistory.car_id == car.id)) is None
    finally:
        _drop(db, car)


# ── ручной статус ────────────────────────────────────────────────────────────

def test_set_status_refusals(db, admin, ivanov):
    holder = _user(db)
    free = _car(db)
    held = _car(db, status="busy", holder_user_id=holder.id, holder_name="Держатель")
    maintenance = _car(db, status="maintenance")
    try:
        with pytest.raises(cars.CarOpError, match="Неизвестный статус"):
            cars.set_status(SqlCarStore(db), admin, free.id, "flying")
        with pytest.raises(cars.CarOpError, match="без держателя"):
            cars.set_status(SqlCarStore(db), admin, free.id, "busy")
        with pytest.raises(cars.CarOpError, match="Сначала оформите возврат"):
            cars.set_status(SqlCarStore(db), admin, held.id, "free")
        with pytest.raises(cars.CarOpError, match="Завести кар на обслуживание"):
            cars.set_status(SqlCarStore(db), ivanov, free.id, "maintenance")
        with pytest.raises(cars.CarOpError, match="Снять кар с обслуживания"):
            cars.set_status(SqlCarStore(db), ivanov, maintenance.id, "free")
        out = cars.set_status(SqlCarStore(db), admin, held.id, "busy")        # busy с держателем — можно
        assert out["status"] == "busy"
    finally:
        _drop(db, free, held, maintenance, holder)


# ── закрепление и карточка ───────────────────────────────────────────────────

def test_assign_employee_refusals(db, admin):
    emp = _employee(db)
    free_emp = _employee(db)
    first = _car(db, assigned_to=emp.id)
    second = _car(db)
    try:
        with pytest.raises(cars.CarOpError, match="Сотрудник не найден"):
            cars.assign_employee(SqlCarStore(db), admin, second.id, 10 ** 9)
        with pytest.raises(cars.CarOpError, match="уже закреплён кар"):
            cars.assign_employee(SqlCarStore(db), admin, second.id, emp.id)
        out = cars.assign_employee(SqlCarStore(db), admin, second.id, free_emp.id)
        assert out["assigned_to"] == free_emp.id and out["assigned_name"] == free_emp.display_name
    finally:
        _drop(db, first, second, free_emp, emp)


def test_edit_car_rename_and_fields(db, admin):
    first = _car(db)
    second = _car(db)
    try:
        with pytest.raises(cars.CarOpError, match="уже есть"):
            cars.edit_car(SqlCarStore(db), admin, second.id, {"number": first.number})
        new_number = "Т" + uuid.uuid4().hex[:8].upper()
        out = cars.edit_car(SqlCarStore(db), admin, second.id,
                            {"number": new_number, "location": "У склада", "note": "царапина",
                             "active": False})
        assert out["number"] == new_number and out["location"] == "У склада"
        assert out["note"] == "царапина" and out["active"] is False
        out = cars.edit_car(SqlCarStore(db), admin, second.id, {"note": "без активности"})
        assert out["note"] == "без активности" and out["active"] is False
    finally:
        _drop(db, first, second)


def test_register_car_refusals(db, admin):
    car = _car(db)
    try:
        with pytest.raises(cars.CarOpError, match="Укажите номер"):
            cars.register_car(SqlCarStore(db), admin, "   ")
        with pytest.raises(cars.CarOpError, match="слишком длинный"):
            cars.register_car(SqlCarStore(db), admin, "x" * 41)
        with pytest.raises(cars.CarOpError, match="уже есть"):
            cars.register_car(SqlCarStore(db), admin, car.number)
    finally:
        _drop(db, car)


# ── места парковки ───────────────────────────────────────────────────────────

def _location(db, name: str) -> CarLocation:
    loc = CarLocation(name="Тестовое " + name + " " + uuid.uuid4().hex[:6])
    db.add(loc)
    db.commit()
    return loc


def test_add_location_requires_name(db, admin):
    with pytest.raises(cars.CarOpError, match="Введите название места"):
        cars.add_location(SqlCarStore(db), admin, "   ")


def test_update_location_paths(db, admin):
    loc = _location(db, "А")
    other = _location(db, "Б")
    car = _car(db, location=loc.name)
    try:
        with pytest.raises(cars.CarOpError, match="Место не найдено"):
            cars.update_location(SqlCarStore(db), admin, 10 ** 9, name="Х")
        with pytest.raises(cars.CarOpError, match="Такое место уже есть"):
            cars.update_location(SqlCarStore(db), admin, loc.id, name=other.name)
        renamed = loc.name + " (новое)"
        cars.update_location(SqlCarStore(db), admin, loc.id, name=renamed, active=False)
        cars.update_location(SqlCarStore(db), admin, loc.id, name=renamed)      # без флага active — не меняется
        db.expire_all()
        assert db.get(CarLocation, loc.id).name == renamed
        assert db.get(CarLocation, loc.id).active is False
        assert db.get(Car, car.id).location == renamed          # текст в карточках обновился
    finally:
        _drop(db, car, loc, other)


def test_delete_location_not_found(db, admin):
    with pytest.raises(NotFound, match="Место не найдено"):
        cars.delete_location(SqlCarStore(db), admin, 10 ** 9)


# ── история и ночной обход ───────────────────────────────────────────────────

def test_car_history_not_found(db):
    with pytest.raises(NotFound, match="Кар не найден"):
        cars.car_history(SqlCarStore(db), 10 ** 9)


def test_night_guards(db, admin):
    car = _car(db)
    try:
        with pytest.raises(cars.CarOpError, match="Смена закрыта"):
            cars.check_car_night(SqlCarStore(db), SimpleNamespace(status="closed", id=0), car, admin,
                                 found=True, location="", canopy=True, charge="",
                                 on_charge=False, condition="ok", trash=False, clean=True,
                                 comment="")
        with pytest.raises(cars.CarOpError, match="Кар отключён"):
            cars.check_car_night(SqlCarStore(db), SimpleNamespace(status="open", id=0),
                                 SimpleNamespace(active=False), admin,
                                 found=True, location="", canopy=True, charge="",
                                 on_charge=False, condition="ok", trash=False, clean=True,
                                 comment="")
        with pytest.raises(cars.CarOpError, match="Смена закрыта"):
            cars.finish_cars_step(SqlCarStore(db), SimpleNamespace(status="closed"), admin)
    finally:
        _drop(db, car)
