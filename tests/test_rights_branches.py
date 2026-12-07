"""Ветви управления доступом (access/application/rights.py): создание своей роли и
проверки параметров роли, удаление назначенной роли, неизвестные роль/группа/
пользователь, конфликт переименования группы, запрет снимать с себя access.manage."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict, NotFound, Validation
from app.core.identity import AccessGroup, Role, User
from app.modules.access.application import rights
from app.modules.access.application.rights import GroupIn, RoleIn
from app.modules.people.application import Employee

BAD_ID = 10**9 + 7


def _principal(db, username: str = "admin") -> Principal:
    user = db.scalar(select(User).where(User.username == username))
    assert user is not None, username
    return Principal(user, db.get(Employee, user.employee_id) if user.employee_id else None)


def test_create_role_generates_free_code(db):
    code = rights.create_role(db, _principal(db), RoleIn(title="Роль " + uuid.uuid4().hex[:6],
                                                         rank=5, max_assignable_rank=3))
    assert code.startswith("role_")
    db.execute(delete(Role).where(Role.code == code))
    db.commit()


@pytest.mark.parametrize("payload, message", [
    (RoleIn(title="Т", rank=0, max_assignable_rank=0), "от 1 до 99"),
    (RoleIn(title="Т", rank=5, max_assignable_rank=9), "выше своего уровня"),
    (RoleIn(title="Администратор", rank=5, max_assignable_rank=3), "с таким названием уже есть"),
])
def test_check_role_rejects_bad_payloads(db, payload, message):
    with pytest.raises(Validation if "названием" not in message else Conflict, match=message):
        rights.create_role(db, _principal(db), payload)


def test_delete_assigned_role_forbidden(db):
    code = rights.create_role(db, _principal(db), RoleIn(title="Роль " + uuid.uuid4().hex[:6],
                                                         rank=5, max_assignable_rank=3))
    user = User(username="u" + uuid.uuid4().hex[:8], password_hash="x", role=code)
    db.add(user)
    db.commit()
    try:
        with pytest.raises(Conflict, match="назначена пользователям"):
            rights.delete_role(db, _principal(db), code)
    finally:
        db.execute(delete(User).where(User.role == code))
        db.execute(delete(Role).where(Role.code == code))
        db.commit()


def test_put_role_unknown(db):
    with pytest.raises(NotFound, match="Неизвестная роль"):
        rights.put_role(db, _principal(db), "no_such_role", rights.GrantsIn(grants={}))


def test_update_group_unknown(db):
    with pytest.raises(NotFound, match="Группа не найдена"):
        rights.update_group(db, _principal(db), BAD_ID, GroupIn(name="Неважно"))


def test_update_group_name_conflict(db):
    a = AccessGroup(name="Группа " + uuid.uuid4().hex[:6])
    b = AccessGroup(name="Группа " + uuid.uuid4().hex[:6])
    db.add_all([a, b])
    db.commit()
    try:
        with pytest.raises(Conflict, match="с таким названием уже есть"):
            rights.update_group(db, _principal(db), a.id, GroupIn(name=b.name))
    finally:
        db.execute(delete(AccessGroup).where(AccessGroup.id.in_([a.id, b.id])))
        db.commit()


def test_put_user_grants_unknown(db):
    with pytest.raises(NotFound, match="Пользователь не найден"):
        rights.put_user_grants(db, _principal(db), BAD_ID, rights.GrantsIn(grants={}))


def test_put_user_grants_self_revoke_manage(db):
    """Нельзя снять с себя право управления доступом."""
    admin = db.scalar(select(User).where(User.username == "admin"))
    with pytest.raises(Conflict, match="Нельзя снять с себя"):
        rights.put_user_grants(db, _principal(db), admin.id,
                               rights.GrantsIn(grants={"access.manage": "deny"}))
