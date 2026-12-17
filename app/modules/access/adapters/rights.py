"""Хранение выдач, ролей и участников в транзакции вызывающего сценария."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from contextlib import AbstractContextManager

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.access_lock import lock_access
from app.core.audit import audit
from app.core.auth import Principal
from app.core.auth_guards import roles_catalog
from app.core.db import transaction
from app.core.errors import NotFound
from app.core.identity import AccessGrant, AccessGroup, AccessGroupMember, Role, User
from app.core.permission_catalog import ACTION_KEYS, GRANTABLE_KEYS, ROLE_DEFAULTS
from app.core.permission_rules import resolve
from app.core.permissions import effective_permissions, principal_permissions, role_permissions
from app.core.roles import ROLE_ADMIN
from app.modules.people.models import Employee

from ..domain.transfer import Participant, TransferRequest, TransferSnapshot
from ..ports.rights import GroupRow, RoleRow, Target


class SqlRightsStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def lock_access(self) -> None:
        lock_access(self.db)

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None:
        audit(self.db, principal, action, target, payload)

    def groups(self) -> Iterable[AccessGroup]:
        return list(self.db.scalars(select(AccessGroup).order_by(AccessGroup.name)))

    def memberships(self) -> Iterable[tuple[int, int]]:
        return [(m.group_id, m.user_id) for m in self.db.scalars(select(AccessGroupMember))]

    def users(self) -> Sequence[User]:
        return list(self.db.scalars(select(User).order_by(User.username)))

    def employee_names(self, ids: set[int]) -> dict[int, str]:
        return {e.id: e.full_name for e in self.db.scalars(select(Employee).where(Employee.id.in_(ids)))}

    def roles(self) -> Iterable[Role]:
        return roles_catalog(self.db)

    def grants(self, target: Target) -> Iterable[tuple[str, str]]:
        key, value = target
        rows = self.db.scalars(select(AccessGrant).filter_by(**{key: value}))
        return [(g.permission, g.effect) for g in rows]

    def replace_grants(self, target: Target, grants: dict[str, str]) -> None:
        key, value = target
        self.db.execute(delete(AccessGrant).filter_by(**{key: value}))
        self.db.add_all([AccessGrant(**{key: value}, permission=k, effect=v) for k, v in grants.items()])

    def role_permissions(self, code: str) -> set[str]:
        return role_permissions(self.db, code)

    def effective_permissions(self, user_id: int, code: str) -> set[str]:
        return effective_permissions(self.db, user_id, code)

    def principal_permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self.db, principal)

    def role_title_taken(self, title: str, code: str) -> bool:
        return self.db.scalar(select(Role).where(Role.title == title, Role.code != code)) is not None

    def role_codes(self) -> set[str]:
        return set(self.db.scalars(select(Role.code)))

    def add_role(self, code: str, title: str, rank: int, max_assignable_rank: int) -> None:
        self.db.add(Role(code=code, title=title, rank=rank, max_assignable_rank=max_assignable_rank, builtin=False))

    def role(self, code: str) -> Role | None:
        return self.db.get(Role, code)

    def user_count(self, code: str) -> int:
        return self.db.scalars(select(func.count()).select_from(User).where(User.role == code)).one()

    def delete_role(self, role: RoleRow) -> None:
        self.db.delete(role)

    def group_name_taken(self, name: str, except_id: int | None = None) -> bool:
        stmt = select(AccessGroup).where(AccessGroup.name == name)
        if except_id is not None:
            stmt = stmt.where(AccessGroup.id != except_id)
        return self.db.scalar(stmt) is not None

    def add_group(self, name: str, description: str) -> int:
        group = AccessGroup(name=name, description=description)
        self.db.add(group)
        self.db.flush()
        return group.id

    def group(self, group_id: int) -> AccessGroup | None:
        return self.db.get(AccessGroup, group_id)

    def delete_group(self, group: GroupRow) -> None:
        self.db.delete(group)

    def members(self, group_id: int) -> Iterable[User]:
        return self.db.scalars(select(User).join(AccessGroupMember, AccessGroupMember.user_id == User.id)
                               .where(AccessGroupMember.group_id == group_id))

    def member_ids(self, group_id: int) -> set[int]:
        return set(self.db.scalars(select(AccessGroupMember.user_id).where(AccessGroupMember.group_id == group_id)))

    def known_user_ids(self, ids: list[int]) -> set[int]:
        return set(self.db.scalars(select(User.id).where(User.id.in_(ids))))

    def replace_members(self, group_id: int, ids: list[int]) -> None:
        self.db.execute(delete(AccessGroupMember).where(AccessGroupMember.group_id == group_id))
        self.db.add_all([AccessGroupMember(group_id=group_id, user_id=u) for u in ids])

    def users_by_id(self, ids: set[int]) -> Iterable[User]:
        return self.db.scalars(select(User).where(User.id.in_(ids)))

    def user(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def snapshot(self, operator_id: int, request: TransferRequest) -> TransferSnapshot:
        def participant(uid: int) -> Participant:
            user = self.user(uid)
            if not user or not (role := self.role(user.role)):
                raise NotFound("Учётная запись или роль не найдена")
            base = ROLE_DEFAULTS.get(user.role, set())
            overrides = dict(self.grants(("role", user.role)))
            groups = {gid: dict(self.grants(("group_id", gid)))
                      for gid, member in self.memberships() if member == uid}
            personal = dict(self.grants(("user_id", uid)))
            names = self.employee_names({user.employee_id}) if user.employee_id else {}
            name = names.get(user.employee_id or 0, user.username)

            def effective(grants: dict[str, str]) -> tuple[str, ...]:
                return tuple(sorted(resolve(base, overrides, list(groups.values()), grants, admin=user.role == ROLE_ADMIN)))

            return Participant(uid, name, user.is_active, user.role, role.rank, role.max_assignable_rank,
                               tuple(sorted(base)), overrides, groups, personal, effective({}), effective(personal))

        return TransferSnapshot(participant(operator_id), participant(request.source_id),
                                participant(request.recipient_id), tuple(sorted(GRANTABLE_KEYS)), ACTION_KEYS)
