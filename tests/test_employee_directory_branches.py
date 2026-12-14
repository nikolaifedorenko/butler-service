"""Ветви справочника сотрудников: контакты, правка карточки (департамент, логин, периоды),
удаление, справочники департаментов и служб. Синтетические записи удаляются за собой."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict, NotFound, Validation
from app.core.identity import User
from app.core.security import hash_password
from app.modules.employees.application import directory as dr
from app.modules.employees.interface.employees import employee_store
from app.modules.people.adapters.orm import Department, Subdivision
from app.modules.people.application import (
    EmergencyContact,
    Employee,
    EmploymentPeriod,
    PositionHistory,
)
from app.modules.timesheet.application.catalog import BlockAssignment


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _emp(db, with_user: bool = False) -> Employee:
    emp = Employee(full_name="Директория Ветки " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    if with_user:
        db.add(User(username="t" + uuid.uuid4().hex[:10], password_hash=hash_password("пароль-123"),
                    role="employee", employee_id=emp.id))
    db.commit()
    return emp


def _drop(db, emp) -> None:
    db.rollback()
    db.execute(delete(User).where(User.employee_id == emp.id))
    for model in (EmergencyContact, BlockAssignment, PositionHistory, EmploymentPeriod):
        db.execute(delete(model).where(model.employee_id == emp.id))
    db.execute(delete(Employee).where(Employee.id == emp.id))
    db.commit()


def _payload(**kw) -> dr.EmployeeIn:
    return dr.EmployeeIn(**{"full_name": "Директория Ветки", "position": "Официант",
                            "schedule_group": "Смена 1", **kw})


def test_cars_by_employee_empty(db):
    assert dr.cars_by_employee(employee_store(db), []) == {}


def test_sync_contacts_skips_blank_names(db):
    emp = _emp(db)
    try:
        dr._sync_contacts(employee_store(db), emp, [dr.ContactIn(name="   "),
                                    dr.ContactIn(name="Мама", phone="1", relation="мать")])
        db.flush()
        names = [c.name for c in emp.contacts]
        assert names == ["Мама"]
    finally:
        _drop(db, emp)


def test_update_employee_card_branches(db, admin):
    dep = Department(name="Деп " + uuid.uuid4().hex[:6])
    db.add(dep)
    db.commit()
    emp = _emp(db)                                     # без учётной записи и периодов
    try:
        out = dr.update_employee(employee_store(db), admin, emp.id, _payload(department_id=dep.id))
        assert out["department_id"] == dep.id
        assert db.scalar(select(EmploymentPeriod).where(EmploymentPeriod.employee_id == emp.id))
        # несуществующий департамент очищает поле
        out = dr.update_employee(employee_store(db), admin, emp.id, _payload(department_id=10 ** 9))
        assert out["department_id"] is None
    finally:
        _drop(db, emp)
        db.execute(delete(Department).where(Department.id == dep.id))
        db.commit()


def test_update_employee_username_branches(db, admin):
    first, second = _emp(db, with_user=True), _emp(db, with_user=True)
    taken = db.scalar(select(User).where(User.employee_id == second.id)).username
    try:
        with pytest.raises(Conflict, match="Такой логин уже занят"):
            dr.update_employee(employee_store(db), admin, first.id, _payload(username=taken))
        free = "t" + uuid.uuid4().hex[:10]
        dr.update_employee(employee_store(db), admin, first.id, _payload(username=free))
        db.expire_all()
        assert db.scalar(select(User).where(User.employee_id == first.id)).username == free
    finally:
        _drop(db, first)
        _drop(db, second)


def test_delete_employee_branches(db, admin):
    from app.core.time import local_date

    already = _emp(db)
    already.deleted_at = local_date()
    db.commit()
    plain = _emp(db)                                   # без учётной записи
    try:
        with pytest.raises(Conflict, match="уже удалён"):
            dr.delete_employee(employee_store(db), admin, already.id)
        out = dr.delete_employee(employee_store(db), admin, plain.id)
        assert out["deleted_at"] is not None
    finally:
        _drop(db, already)
        _drop(db, plain)


def test_department_rename_errors(db, admin):
    dep = Department(name="Деп " + uuid.uuid4().hex[:6])
    other = Department(name="Деп " + uuid.uuid4().hex[:6])
    db.add_all([dep, other])
    db.commit()
    try:
        with pytest.raises(NotFound, match="Департамент не найден"):
            dr.rename_department(employee_store(db), admin, 10 ** 9, dr.DepartmentIn(name="Х"))
        with pytest.raises(Validation, match="не может быть пустым"):
            dr.rename_department(employee_store(db), admin, dep.id, dr.DepartmentIn(name="  "))
        with pytest.raises(Conflict, match="уже есть"):
            dr.rename_department(employee_store(db), admin, dep.id, dr.DepartmentIn(name=other.name))
    finally:
        db.rollback()
        db.execute(delete(Department).where(Department.id.in_([dep.id, other.id])))
        db.commit()


def test_subdivision_errors(db, admin):
    sub = Subdivision(name="Служба " + uuid.uuid4().hex[:6])
    other = Subdivision(name="Служба " + uuid.uuid4().hex[:6])
    db.add_all([sub, other])
    db.commit()
    try:
        with pytest.raises(Validation, match="не может быть пустым"):
            dr.create_subdivision(employee_store(db), admin, dr.SubdivisionIn(name=" "))
        with pytest.raises(NotFound, match="Служба не найдена"):
            dr.rename_subdivision(employee_store(db), admin, 10 ** 9, dr.SubdivisionIn(name="Х"))
        with pytest.raises(Validation, match="не может быть пустым"):
            dr.rename_subdivision(employee_store(db), admin, sub.id, dr.SubdivisionIn(name=" "))
        with pytest.raises(Conflict, match="уже есть"):
            dr.rename_subdivision(employee_store(db), admin, sub.id, dr.SubdivisionIn(name=other.name))
        with pytest.raises(NotFound, match="Служба не найдена"):
            dr.delete_subdivision(employee_store(db), admin, 10 ** 9)
    finally:
        db.rollback()
        db.execute(delete(Subdivision).where(Subdivision.id.in_([sub.id, other.id])))
        db.commit()
