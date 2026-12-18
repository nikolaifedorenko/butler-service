"""Общий каталог прав из манифестов и базовые наборы для ролей."""
from collections.abc import Iterable

from .manifest import Perm
from .roles import ROLE_ADMIN, ROLE_EMPLOYEE, ROLE_MANAGER, ROLE_SUPERVISOR

# Каталог собирают манифесты модулей: load_catalog() вызывает
# bootstrap/registry.wire(). Объекты заполняются на месте — модули держат на них ссылки.
PERMISSIONS: list[dict] = []
ALL_KEYS: list[str] = []
GRANTABLE_KEYS: set[str] = set()
_ADMIN_ONLY_KEYS: set[str] = set()
ROLE_DEFAULTS: dict[str, set[str]] = {ROLE_ADMIN: set(), ROLE_MANAGER: set(),
                                      ROLE_SUPERVISOR: set(), ROLE_EMPLOYEE: set()}


def load_catalog(perms: Iterable[Perm]) -> None:
    """Каталог прав и права ролей по умолчанию из манифестов; администратору — все права."""
    perms = list(perms)
    PERMISSIONS[:] = [
        {"key": p.key, "section": p.section, "title": p.title} | ({"admin_only": True} if p.admin_only else {})
        for p in perms
    ]
    ALL_KEYS[:] = [p.key for p in perms]
    GRANTABLE_KEYS.clear()
    GRANTABLE_KEYS.update(p.key for p in perms if not p.admin_only)
    _ADMIN_ONLY_KEYS.clear()
    _ADMIN_ONLY_KEYS.update(p.key for p in perms if p.admin_only)
    for keys in ROLE_DEFAULTS.values():
        keys.clear()
    ROLE_DEFAULTS[ROLE_ADMIN].update(ALL_KEYS)
    for p in perms:
        for role in p.roles:
            ROLE_DEFAULTS[role].add(p.key)


ACTION_KEYS = {
    "board.read": ("stays.view", "stays.occupancy"),
    "board.export": ("stays.view", "stays.occupancy", "stays.export"),
    "fund.snapshot": ("stays.view", "stays.occupancy", "stays.setup", "stays.mine",
                      "stays.guests", "stays.edit", "stays.mine_guest_edit"),
    "fund.read": ("stays.view", "stays.occupancy", "stays.setup", "stays.mine"),
    "guests.card": ("stays.guests", "stays.mine", "stays.mine_guest_edit"),
    "guests.read": ("stays.view", "stays.guests", "stays.mine_guest_edit"),
    "guests.boards": ("stays.guests", "stays.mine"),
    "guests.edit": ("stays.edit", "stays.mine_guest_edit"),
    "reservations.read": ("stays.edit", "stays.mine", "stays.mine_res_edit"),
    "coverage.read": ("stays.assign", "stays.view"),
    "tasks.read": ("tasks.view", "tasks.assign"),
    "notify.chats": ("settings.edit", "night.edit"),
}
