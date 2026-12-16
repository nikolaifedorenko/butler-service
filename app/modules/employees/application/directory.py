"""Сотрудники: карточка, приём, правка, история, скрытие; справочники департаментов и служб.

Приём создаёт сотрудника, учётную запись, первую должность, блок графика и период работы
одной операцией. Должность и блок графика при правке карточки меняются с сегодняшней даты и
остаются в истории. Скрытый сотрудник исчезает из списков, его история сохраняется.
Переводы, увольнение и повторный приём с произвольной даты — в ``lifecycle.py``.
Каждая операция — одна транзакция вместе с записью аудита.
"""
from __future__ import annotations

import secrets
import string

from pydantic import BaseModel, field_validator

from app.core.errors import Conflict, NotFound, Validation
from app.core.format import normalize_hex_color
from app.core.principal import Principal
from app.core.roles import ROLE_EMPLOYEE
from app.core.security import MIN_PASSWORD_LEN, hash_password
from app.core.time import local_date
from app.modules.cars.application import catalog as car_catalog
from app.modules.cars.ports.store import Car
from app.modules.people.application import (
    normalize_group,
    open_period,
    periods_of,
    slugify_username,
    suggest_genitive,
)

from ..ports.store import ContactData, Employee
from .lifecycle import Directory, normalize_block_history, operation, parse_date, touch_block, touch_position

# Символы начального пароля: латиница и цифры без визуально похожих (0 и O, 1, l и I) —
# такой пароль легко продиктовать.
_LOOKALIKE = set("lo" "IO" "01")
_INITIAL_CHARS = "".join(c for c in string.ascii_lowercase + string.ascii_uppercase + string.digits
                         if c not in _LOOKALIKE)


def _check_password(password: str | None) -> None:
    """Пароль, который задаёт руководитель, — по тому же правилу, что смена своего."""
    if password and len(password) < MIN_PASSWORD_LEN:
        raise Validation(f"Пароль слишком короткий (минимум {MIN_PASSWORD_LEN} символов)")


def _initial_password() -> str:
    """Случайный пароль новой учётной записи: показывается один раз — в ответе на приём."""
    return "".join(secrets.choice(_INITIAL_CHARS) for _ in range(12))


_CAR_UNSET = object()      # «кар не предзагружен» — отличается от «кара нет» (None)


def employee_dict(db: Directory, e: Employee, with_user: bool = False, car=_CAR_UNSET) -> dict:
    data = {
        "id": e.id, "full_name": e.full_name, "short_name": e.short_name or e.display_name,
        "full_name_genitive": e.full_name_genitive or "",
        "full_name_genitive_hint": e.full_name_genitive or suggest_genitive(e.full_name),
        "position": e.position, "phone": e.phone,
        "tab_number": e.tab_number or "",
        "hired_at": e.hired_at.isoformat() if e.hired_at else None,
        "emergency_name": e.emergency_name or "", "emergency_phone": e.emergency_phone or "",
        "telegram": e.telegram or "", "email": e.email or "",
        "dismissed_at": e.dismissed_at.isoformat() if e.dismissed_at else None,
        "contacts": [{"id": c.id, "name": c.name, "phone": c.phone, "relation": c.relation}
                     for c in e.contacts] if hasattr(e, "contacts") else [],
        "department_id": e.department_id,
        "department": e.department.name if e.department else None,
        "nationality": e.nationality or "",
        "subdivision": e.subdivision or "",
        "schedule_group": e.schedule_group or "", "group_color": e.group_color or "#8a94a6",
        "schedule_pattern": e.schedule_pattern or "",
        "active": e.active,
        "deleted": e.deleted_at is not None,
        "deleted_at": e.deleted_at.isoformat() if e.deleted_at else None,
    }
    if with_user:
        data["username"] = e.user.username if e.user else None
        data["role"] = e.user.role if e.user else None
    # закреплённый электрокар: из предзагруженной карты (список сотрудников) или одним запросом
    if car is _CAR_UNSET:
        car = car_catalog.assigned_car(db.cars, e.id)
    data["assigned_car_id"] = car.id if car else None
    data["assigned_car_number"] = car.number if car else ""
    return data


def cars_by_employee(db: Directory, employee_ids: list[int]) -> dict[int, Car]:
    """Закреплённые кары одним запросом: {employee_id: Car}."""
    return car_catalog.cars_by_employee(db.cars, employee_ids)


class ContactIn(BaseModel):
    name: str
    phone: str = ""
    relation: str = ""


class EmployeeIn(BaseModel):
    full_name: str
    short_name: str = ""
    full_name_genitive: str = ""
    position: str = ""
    phone: str = ""
    tab_number: str = ""
    hired_at: str | None = None          # YYYY-MM-DD
    emergency_name: str = ""
    emergency_phone: str = ""
    telegram: str = ""
    email: str = ""
    contacts: list[ContactIn] = []
    department_id: int | None = None
    nationality: str = ""          # гражданство — для документов
    subdivision: str = ""          # служба/подразделение в официальных документах
    schedule_group: str = ""
    group_color: str = "#8a94a6"
    username: str | None = None
    password: str | None = None
    role: str | None = None     # не передана — при правке роль не меняется

    @field_validator("group_color", mode="before")
    @classmethod
    def _valid_group_color(cls, v):
        return normalize_hex_color(v, "#8a94a6")


def _sync_contacts(db: Directory, emp: Employee, contacts: list[ContactIn]) -> None:
    db.replace_contacts(emp, [ContactData(c.name.strip(), c.phone.strip(), c.relation.strip())
                              for c in contacts if c.name.strip()])


def list_employees(db: Directory, include_deleted: bool = False) -> list[dict]:
    """Сотрудники с учётной записью и закреплённым каром; скрытые — только по запросу."""
    emps = db.employees(include_deleted)
    cars = cars_by_employee(db, [e.id for e in emps])
    return [employee_dict(db, e, with_user=True, car=cars.get(e.id)) for e in emps]


@operation
def create_employee(db: Directory, principal: Principal, payload: EmployeeIn) -> dict:
    role = payload.role or ROLE_EMPLOYEE
    db.check_access(principal, None, role)
    _check_password(payload.password)
    hired = parse_date(payload.hired_at) or local_date()
    department_id = None
    if payload.department_id:
        dep = db.department(payload.department_id)
        if dep is None:
            raise Validation("Департамент не найден")
        department_id = dep.id
    emp = db.add_employee(
        full_name=payload.full_name.strip(), short_name=payload.short_name.strip(),
        full_name_genitive=payload.full_name_genitive.strip(),
        position=payload.position.strip(), phone=payload.phone.strip(),
        tab_number=payload.tab_number.strip(), hired_at=hired,
        emergency_name=payload.emergency_name.strip(), emergency_phone=payload.emergency_phone.strip(),
        telegram=payload.telegram.strip(), email=payload.email.strip(),
        nationality=payload.nationality.strip(), subdivision=payload.subdivision.strip(),
        department_id=department_id,
        schedule_group=normalize_group(payload.schedule_group.strip()),
        group_color=payload.group_color,
        schedule_pattern="",
    )
    db.flush()

    if emp.position:
        db.add_position(emp.id, emp.position, hired)
    if emp.schedule_group:
        db.add_block(emp.id, emp.schedule_group, hired, {})
    open_period(db.periods, emp, hired, note="приём на работу", user_id=principal.user.id)

    username = (payload.username or slugify_username(emp.full_name)).strip().lower()
    if db.username_taken(username):
        username = f"{username}{emp.id}"
    password = payload.password or _initial_password()
    db.add_user(username, hash_password(password), role, emp.id)
    _sync_contacts(db, emp, payload.contacts)
    db.audit(principal, "employee_create", f"employee:{emp.id}",
          {"full_name": emp.full_name, "username": username, "role": role})
    db.flush()
    data = employee_dict(db, emp, with_user=True)
    # пароль в ответе — только сгенерированный (его больше нигде не узнать); введённый
    # администратором он и так знает — не гоняем его по сети и не показываем на экране
    data["initial_password"] = None if payload.password else password
    return data


@operation
def update_employee(db: Directory, principal: Principal, employee_id: int, payload: EmployeeIn) -> dict:
    emp = db.employee(employee_id)
    if not emp:
        raise NotFound("Сотрудник не найден")
    db.check_access(principal, emp.user, payload.role)
    _check_password(payload.password)
    changes: dict = {}

    today = local_date()
    emp.full_name = payload.full_name.strip()
    emp.short_name = payload.short_name.strip()
    emp.full_name_genitive = payload.full_name_genitive.strip()
    emp.phone = payload.phone.strip()
    emp.tab_number = payload.tab_number.strip()
    emp.hired_at = parse_date(payload.hired_at) or emp.hired_at
    emp.emergency_name = payload.emergency_name.strip()
    emp.emergency_phone = payload.emergency_phone.strip()
    emp.telegram = payload.telegram.strip()
    emp.email = payload.email.strip()
    emp.nationality = payload.nationality.strip()
    emp.subdivision = payload.subdivision.strip()
    if payload.department_id:
        dep = db.department(payload.department_id)
        emp.department_id = dep.id if dep else None
    else:
        emp.department_id = None
    emp.group_color = payload.group_color

    # должность и блок меняются с фиксацией даты (история / переводы)
    touch_position(db, emp, payload.position.strip(), today)
    emp.position = payload.position.strip()
    new_group = normalize_group(payload.schedule_group.strip())
    touch_block(db, emp, new_group, today)
    emp.schedule_group = new_group
    normalize_block_history(db, emp)
    if not periods_of(db.periods, emp.id):
        open_period(db.periods, emp, emp.hired_at or today, note="восстановлено при редактировании",
                    user_id=principal.user.id)

    if emp.user:
        if payload.role and payload.role != emp.user.role:
            changes["role"] = [emp.user.role, payload.role]
            emp.user.role = payload.role
        if payload.username and payload.username.strip().lower() != emp.user.username:
            new_username = payload.username.strip().lower()
            if db.username_taken(new_username, emp.user.id):
                raise Conflict("Такой логин уже занят")
            changes["username"] = [emp.user.username, new_username]
            emp.user.username = new_username
        if payload.password:
            emp.user.password_hash = hash_password(payload.password)
            changes["password_changed"] = True
        if "role" in changes or "password_changed" in changes:
            # прежние сессии (в том числе украденная cookie) больше не действуют
            db.revoke_sessions(emp.user.id)
    _sync_contacts(db, emp, payload.contacts)
    db.audit(principal, "employee_update", f"employee:{emp.id}", {"full_name": emp.full_name, **changes})
    db.flush()
    return employee_dict(db, emp, with_user=True)


def employee_history(db: Directory, employee_id: int) -> dict:
    """История должностей и принадлежность к блокам графика с датами."""
    emp = db.employee(employee_id)
    if not emp:
        raise NotFound("Сотрудник не найден")
    pos = db.positions(employee_id)
    periods = periods_of(db.periods, emp.id)
    card = db.timesheet_history(emp)
    return {
        "positions": [{"position": p.position, "start": p.start_date.isoformat(),
                       "end": p.end_date.isoformat() if p.end_date else None} for p in pos],
        "blocks": [{**b, "group": normalize_group(b["group"])} for b in card["blocks"]],
        "current_value": card["current_value"],
        "employment": [{"start": p.start_date.isoformat(),
                        "end": p.end_date.isoformat() if p.end_date else None,
                        "note": p.note or "", "current": p.end_date is None} for p in periods],
        "bank_adjustments": card["bank_adjustments"],
        "bank_now": card["bank_now"],
    }


@operation
def delete_employee(db: Directory, principal: Principal, employee_id: int) -> dict:
    """«Полное удаление»: сотрудник исчезает из списков и графика, но ВСЯ история
 сохраняется — записи помечаются deleted_at."""
    emp = db.employee(employee_id)
    if not emp:
        raise NotFound("Сотрудник не найден")
    db.check_access(principal, emp.user, ROLE_EMPLOYEE)
    if emp.deleted_at:
        raise Conflict("Сотрудник уже удалён")
    emp.deleted_at = local_date()
    emp.active = False
    if emp.user:
        emp.user.is_active = False
        db.revoke_sessions(emp.user.id)   # сессии завершаются
    db.audit(principal, "employee_delete", f"employee:{emp.id}",
          {"full_name": emp.full_name, "note": "данные истории сохранены"})
    return employee_dict(db, emp, with_user=True)


# ─────────────────────────────── подразделения ───────────────────────────────
def list_departments(db: Directory) -> list[dict]:
    deps = db.departments()
    return [{"id": d.id, "name": d.name} for d in deps]


class DepartmentIn(BaseModel):
    name: str


@operation
def create_department(db: Directory, principal: Principal, payload: DepartmentIn) -> dict:
    name = payload.name.strip()
    if not name:
        raise Validation("Название департамента не может быть пустым")
    if db.department_taken(name):
        raise Conflict(f"Департамент «{name}» уже есть")
    dep = db.add_department(name)
    db.audit(principal, "department_create", name)
    db.flush()
    return {"id": dep.id, "name": dep.name}


@operation
def rename_department(db: Directory, principal: Principal, dep_id: int, payload: DepartmentIn) -> dict:
    dep = db.department(dep_id)
    if not dep:
        raise NotFound("Департамент не найден")
    name = payload.name.strip()
    if not name:
        raise Validation("Название департамента не может быть пустым")
    other = db.department_taken(name, dep_id)
    if other:
        raise Conflict(f"Департамент «{name}» уже есть")
    old = dep.name
    dep.name = name
    db.audit(principal, "department_rename", f"department:{dep_id}", {"before": old, "after": name})
    return {"id": dep.id, "name": dep.name}


@operation
def delete_department(db: Directory, principal: Principal, dep_id: int) -> dict:
    """Удалить департамент: у привязанных сотрудников поле очищается (история остаётся)."""
    dep = db.department(dep_id)
    if not dep:
        raise NotFound("Департамент не найден")
    linked = db.department_employees(dep_id)
    for emp in linked:
        emp.department_id = None
    db.delete_entry(dep)
    db.audit(principal, "department_delete", f"department:{dep_id}",
          {"name": dep.name, "unlinked_employees": len(linked)})
    return {"ok": True, "unlinked_employees": len(linked)}


# ──────────────────────── службы/подразделения (справочник) ────────────────────────
def list_subdivisions(db: Directory) -> list[dict]:
    subs = db.subdivisions()
    return [{"id": s.id, "name": s.name} for s in subs]


class SubdivisionIn(BaseModel):
    name: str


@operation
def create_subdivision(db: Directory, principal: Principal, payload: SubdivisionIn) -> dict:
    name = payload.name.strip()
    if not name:
        raise Validation("Название службы не может быть пустым")
    if db.subdivision_taken(name):
        raise Conflict(f"Служба «{name}» уже есть")
    sub = db.add_subdivision(name)
    db.audit(principal, "subdivision_create", name)
    db.flush()
    return {"id": sub.id, "name": sub.name}


@operation
def rename_subdivision(db: Directory, principal: Principal, sub_id: int, payload: SubdivisionIn) -> dict:
    """Переименовать службу — у сотрудников значение обновляется следом."""
    sub = db.subdivision(sub_id)
    if not sub:
        raise NotFound("Служба не найдена")
    name = payload.name.strip()
    if not name:
        raise Validation("Название службы не может быть пустым")
    other = db.subdivision_taken(name, sub_id)
    if other:
        raise Conflict(f"Служба «{name}» уже есть")
    old = sub.name
    updated = 0
    for emp in db.subdivision_employees(old):
        emp.subdivision = name
        updated += 1
    sub.name = name
    db.audit(principal, "subdivision_rename", f"subdivision:{sub_id}",
          {"before": old, "after": name, "employees_updated": updated})
    return {"id": sub.id, "name": sub.name, "employees_updated": updated}


@operation
def delete_subdivision(db: Directory, principal: Principal, sub_id: int) -> dict:
    """Удалить службу: у сотрудников, где она указана, поле очищается."""
    sub = db.subdivision(sub_id)
    if not sub:
        raise NotFound("Служба не найдена")
    updated = 0
    for emp in db.subdivision_employees(sub.name):
        emp.subdivision = ""
        updated += 1
    db.delete_entry(sub)
    db.audit(principal, "subdivision_delete", f"subdivision:{sub_id}",
          {"name": sub.name, "employees_cleared": updated})
    return {"ok": True, "employees_cleared": updated}
