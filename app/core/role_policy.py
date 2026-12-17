"""Общие правила иерархии для управления доступом, сотрудниками и сеансами."""
from collections.abc import Mapping
from typing import Protocol

from .errors import Forbidden, Validation
from .principal import Principal


class RankedRole(Protocol):
    @property
    def title(self) -> str: ...
    @property
    def rank(self) -> int: ...
    @property
    def max_assignable_rank(self) -> int: ...


def assignment_limit(principal: Principal, roles: Mapping[str, RankedRole]) -> int:
    mine = roles.get(principal.role)
    return mine.max_assignable_rank if mine else -1


def check_account(principal: Principal, roles: Mapping[str, RankedRole], target_role: str | None,
                  new_role: str | None = None) -> None:
    if new_role is not None and new_role not in roles:
        raise Validation(f"Неизвестная роль пользователя: {new_role}")
    limit = assignment_limit(principal, roles)
    if limit < 0:
        raise Forbidden("Недостаточно прав: управление учётными записями")
    if target_role is not None:
        target = roles.get(target_role)
        if target is not None and target.rank > limit:
            raise Forbidden(f"Изменять учётную запись с ролью «{target.title}» вам нельзя")
    if new_role is not None and roles[new_role].rank > limit:
        raise Forbidden(f"Назначать роль «{roles[new_role].title}» вам нельзя")


def check_role(principal: Principal, roles: Mapping[str, RankedRole], role: RankedRole) -> None:
    if role.rank > assignment_limit(principal, roles):
        raise Forbidden(f"Права роли «{role.title}» вам менять нельзя")


def is_personal_admin(principal: Principal) -> bool:
    """Для личного второго фактора важна роль владельца сеанса, без делегирования."""
    return principal.is_admin and principal.user.is_active


def check_admin(principal: Principal, permissions: set[str]) -> None:
    if not is_personal_admin(principal) or "access.manage" not in permissions:
        raise Forbidden("Доступно только администратору от своего имени")
