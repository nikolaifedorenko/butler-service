"""Страж иерархии ролей: can_manage_user (ядро, R5).

Это НЕ право из каталога PERMISSIONS, а правило анти-эскалации: нельзя создать или изменить
учётку с ролью выше той, что разрешено назначать. Уровни ролей (ADR-0011) —
данные таблицы roles: rank роли и max_assignable_rank её обладателя. Отказ — ``Forbidden``,
неизвестная роль — ``Validation`` (core/errors.py).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import Principal
from .identity import Role, User
from .role_policy import assignment_limit, check_account


def can_manage_user(db: Session, principal: Principal, target_user: User | None,
                    new_role: str | None = None) -> None:
    """Можно ли управлять учёткой target_user и назначать ей new_role.

    Разрешено, если уровень роли цели и назначаемой роли не выше max_assignable_rank роли
    действующего. Встроенные уровни повторяют прежние правила: admin — всё; manager — всё,
    кроме admin; supervisor — только employee; employee — ничего. Неизвестная роль — 422.
    """
    roles = {r.code: r for r in db.scalars(select(Role))}
    check_account(principal, roles, target_user.role if target_user is not None else None, new_role)


def roles_catalog(db: Session) -> list[Role]:
    """Все роли: от старшей к младшей."""
    return list(db.scalars(select(Role).order_by(Role.rank.desc(), Role.title)))


def assignable_roles(db: Session, principal: Principal) -> list[str]:
    """Коды ролей, которые principal может назначать (то же правило, что can_manage_user)."""
    roles = roles_catalog(db)
    limit = assignment_limit(principal, {r.code: r for r in roles})
    return [r.code for r in roles if r.rank <= limit]
