"""Права доступа: базовые права ролей, свои роли, группы доступа, индивидуальные права.

Право пользователя складывается из прав роли, групп и личных выдач; запрет сильнее разрешения.
Выдавать можно только то, что есть у самого действующего, и только тем, чьими учётными
записями он управляет по иерархии ролей, — одно правило для пользователя, роли и группы.
Каждая операция — одна транзакция вместе с записью аудита.
"""
from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel

from app.core.errors import Conflict, Forbidden, NotFound, Validation
from app.core.operation import Commit, atomic
from app.core.permission_catalog import GRANTABLE_KEYS, PERMISSIONS, ROLE_DEFAULTS
from app.core.principal import Principal

from ..ports.rights import RightsStore, RoleRow, Target

EFFECTS = ("allow", "deny")
_rights_store: Callable[[Commit], RightsStore]


def set_rights_store(factory: Callable[[Commit], RightsStore]) -> None:
    global _rights_store
    _rights_store = factory


def rights_store(db: Commit) -> RightsStore:
    return _rights_store(db)


def catalog(db: Commit) -> dict:
    """Экран «Права доступа»: каталог прав, роли, группы и пользователи с итоговыми правами."""
    store = rights_store(db)
    groups = store.groups()
    members: dict[int, list[int]] = {}
    for group_id, user_id in store.memberships():
        members.setdefault(group_id, []).append(user_id)
    users = store.users()
    emp_ids = {u.employee_id for u in users if u.employee_id}
    emps = store.employee_names(emp_ids) if emp_ids else {}
    return {
        "permissions": PERMISSIONS,
        "roles": [{"role": r.code, "title": r.title, "rank": r.rank,
                   "max_assignable_rank": r.max_assignable_rank, "builtin": r.builtin,
                   "users": sum(1 for u in users if u.role == r.code),
                   "defaults": sorted(ROLE_DEFAULTS.get(r.code, set())),
                   "overrides": dict(store.grants(("role", r.code))),
                   "effective": sorted(store.role_permissions(r.code))} for r in store.roles()],
        "groups": [{"id": g.id, "name": g.name, "description": g.description, "members": members.get(g.id, []),
                    "grants": dict(store.grants(("group_id", g.id)))}
                   for g in groups],
        "users": [{"id": u.id, "username": u.username, "role": u.role, "active": u.is_active,
                   "name": emps.get(u.employee_id, u.username) if u.employee_id is not None else u.username,
                   "groups": [g for g, ms in members.items() if u.id in ms],
                   "grants": dict(store.grants(("user_id", u.id))),
                   "effective": sorted(store.effective_permissions(u.id, u.role))} for u in users],
    }


class GrantsIn(BaseModel):
    grants: dict[str, str]           # permission → allow | deny | default


def _replace_grants(store: RightsStore, target: Target, grants: dict[str, str]) -> dict:
    bad = [k for k, v in grants.items() if k not in GRANTABLE_KEYS or v not in (*EFFECTS, "default")]
    if bad:
        raise Validation(f"Неизвестные права или значения: {', '.join(bad)}")
    clean = {k: v for k, v in grants.items() if v in EFFECTS}
    store.replace_grants(target, clean)
    return clean


class RoleIn(BaseModel):
    title: str
    rank: int                   # уровень: кто может управлять учётками с этой ролью
    max_assignable_rank: int    # до какого уровня её обладатель управляет учётками (-1 — никого)


def _check_role(store: RightsStore, payload: RoleIn, code: str = "") -> str:
    title = payload.title.strip()
    if not title:
        raise Validation("Укажите название роли")
    if not 0 < payload.rank < 100:
        raise Validation("Уровень своей роли — от 1 до 99 (100 — администратор)")
    if not -1 <= payload.max_assignable_rank <= payload.rank:
        raise Validation("Роль не может назначать роли выше своего уровня")
    if store.role_title_taken(title, code):
        raise Conflict("Роль с таким названием уже есть")
    return title


@atomic(rights_store)
def create_role(db: Commit, principal: Principal, payload: RoleIn) -> str:
    """Своя роль: прав по умолчанию у неё нет, они выдаются отдельно. Возвращает код роли."""
    store = rights_store(db)
    title = _check_role(store, payload)
    taken = store.role_codes()
    code = next(f"role_{n}" for n in range(1, len(taken) + 2) if f"role_{n}" not in taken)
    store.add_role(code, title, payload.rank, payload.max_assignable_rank)
    store.audit(principal, "access_role_create", f"role:{code}", payload.model_dump())
    return code


def _custom_role(store: RightsStore, code: str) -> RoleRow:
    role = store.role(code)
    if role is None:
        raise NotFound("Неизвестная роль")
    if role.builtin:
        raise Conflict("Встроенную роль менять и удалять нельзя — только её права")
    return role


@atomic(rights_store)
def update_role(db: Commit, principal: Principal, code: str, payload: RoleIn) -> None:
    store = rights_store(db)
    role = _custom_role(store, code)
    role.title = _check_role(store, payload, code)
    role.rank, role.max_assignable_rank = payload.rank, payload.max_assignable_rank
    store.audit(principal, "access_role_update", f"role:{code}", payload.model_dump())


@atomic(rights_store)
def delete_role(db: Commit, principal: Principal, code: str) -> None:
    store = rights_store(db)
    role = _custom_role(store, code)
    used = store.user_count(code)
    if used:
        raise Conflict(f"Роль назначена пользователям ({used}) — сначала смените им роль")
    store.replace_grants(("role", code), {})
    store.delete_role(role)
    store.audit(principal, "access_role_delete", f"role:{code}", {"title": role.title})


@atomic(rights_store)
def put_role(db: Commit, principal: Principal, role: str, payload: GrantsIn) -> None:
    store = rights_store(db)
    target = store.role(role)
    if target is None:
        raise NotFound("Неизвестная роль")
    store.can_manage_role(principal, target)
    _guard_widening(store, principal, ("role", role), payload.grants)
    clean = _replace_grants(store, ("role", role), payload.grants)
    store.audit(principal, "access_role", f"role:{role}", clean)


class GroupIn(BaseModel):
    name: str
    description: str = ""


@atomic(rights_store)
def create_group(db: Commit, principal: Principal, payload: GroupIn) -> int:
    store = rights_store(db)
    name = payload.name.strip()
    if not name:
        raise Validation("Укажите название группы")
    if store.group_name_taken(name):
        raise Conflict("Группа с таким названием уже есть")
    group_id = store.add_group(name, payload.description.strip())
    store.audit(principal, "access_group_create", f"group:{group_id}", {"name": name})
    return group_id


@atomic(rights_store)
def update_group(db: Commit, principal: Principal, group_id: int, payload: GroupIn) -> None:
    store = rights_store(db)
    g = store.group(group_id)
    if not g:
        raise NotFound("Группа не найдена")
    name = payload.name.strip() or g.name
    if name != g.name and store.group_name_taken(name, group_id):
        raise Conflict("Группа с таким названием уже есть")
    before = {"name": g.name, "description": g.description}
    g.name, g.description = name, payload.description.strip()
    store.audit(principal, "access_group_update", f"group:{g.id}", {"before": before, "after": payload.model_dump()})


@atomic(rights_store)
def delete_group(db: Commit, principal: Principal, group_id: int) -> None:
    store = rights_store(db)
    g = store.group(group_id)
    if not g:
        raise NotFound("Группа не найдена")
    # удаление выводит из группы всех участников — те же правила, что для состава
    _guard_members(store, principal, group_id, set())
    store.replace_grants(("group_id", group_id), {})
    store.replace_members(group_id, [])
    store.audit(principal, "access_group_delete", f"group:{group_id}", {"name": g.name})
    store.delete_group(g)


@atomic(rights_store)
def put_group_grants(db: Commit, principal: Principal, group_id: int, payload: GrantsIn) -> None:
    store = rights_store(db)
    if not store.group(group_id):
        raise NotFound("Группа не найдена")
    # права группы действуют на всех её участников — каждым надо уметь управлять
    for u in store.members(group_id):
        store.can_manage_user(principal, u)
    _guard_widening(store, principal, ("group_id", group_id), payload.grants)
    clean = _replace_grants(store, ("group_id", group_id), payload.grants)
    store.audit(principal, "access_group_grants", f"group:{group_id}", clean)


class MembersIn(BaseModel):
    user_ids: list[int]


@atomic(rights_store)
def put_members(db: Commit, principal: Principal, group_id: int, payload: MembersIn) -> None:
    store = rights_store(db)
    if not store.group(group_id):
        raise NotFound("Группа не найдена")
    ids = sorted(set(payload.user_ids))
    # пользователи проверяются до перезаписи состава
    if ids:
        found = store.known_user_ids(ids)
        missing = [i for i in ids if i not in found]
        if missing:
            raise Validation(f"Пользователи не найдены: {', '.join(map(str, missing))}")
    _guard_members(store, principal, group_id, set(ids))
    store.replace_members(group_id, ids)
    store.audit(principal, "access_group_members", f"group:{group_id}", {"user_ids": ids})


def _raise_widened(keys: set[str]) -> None:
    if keys:
        titles = {p["key"]: p["title"] for p in PERMISSIONS}
        listed = ", ".join(f"«{titles.get(k, k)}» ({k})" for k in sorted(keys))
        raise Forbidden(f"Нельзя выдать право, которого нет у вас: {listed}")


def _guard_widening(store: RightsStore, principal: Principal, target: Target, grants: dict[str, str]) -> None:
    """Права нельзя расширить сверх своих: новое allow
    либо снятие deny с права, которого у действующего нет. Уже стоящие выдачи (например,
    от администратора) не мешают править остальное. Одно правило для пользователя, роли
    и группы — иначе ограничение обходилось бы через соседнюю вкладку «Доступа»."""
    before = dict(store.grants(target))
    after = {k: v for k, v in grants.items() if v in EFFECTS}
    mine = store.principal_permissions(principal)
    _raise_widened({k for k in set(before) | set(after) if k not in mine and (
        (after.get(k) == "allow" and before.get(k) != "allow")
        or (before.get(k) == "deny" and after.get(k) != "deny"))})


def _guard_members(store: RightsStore, principal: Principal, group_id: int, ids: set[int]) -> None:
    """Состав группы — тоже выдача прав: вошедший получает её allow, вышедший теряет её deny.
    Менять состав можно только для тех, чьими учётками действующий управляет."""
    before = store.member_ids(group_id)
    added, removed = ids - before, before - ids
    if not added and not removed:
        return
    for u in store.users_by_id(added | removed):
        store.can_manage_user(principal, u)
    grants = store.grants(("group_id", group_id))
    mine = store.principal_permissions(principal)
    _raise_widened({key for key, effect in grants if key not in mine and (
        (effect == "allow" and added) or (effect == "deny" and removed))})


@atomic(rights_store)
def put_user_grants(db: Commit, principal: Principal, user_id: int, payload: GrantsIn) -> None:
    store = rights_store(db)
    u = store.user(user_id)
    if not u:
        raise NotFound("Пользователь не найден")
    if u.id == principal.user.id and payload.grants.get("access.manage") == "deny":
        raise Conflict("Нельзя снять с себя право управления доступом")
    # индивидуальные права — по иерархии учёток: ранг цели как в can_manage_user
    store.can_manage_user(principal, u)
    _guard_widening(store, principal, ("user_id", user_id), payload.grants)
    clean = _replace_grants(store, ("user_id", user_id), payload.grants)
    store.audit(principal, "access_user_grants", f"user:{u.username}", clean)
