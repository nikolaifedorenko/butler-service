"""Правила изменения прав на снимках до и после операции."""
from collections.abc import Iterable

from app.core.errors import Validation

EFFECTS = ("allow", "deny")


def role_title(title: str, rank: int, max_assignable_rank: int) -> str:
    title = title.strip()
    if not title:
        raise Validation("Укажите название роли")
    if not 0 < rank < 100:
        raise Validation("Уровень своей роли — от 1 до 99 (100 — администратор)")
    if not -1 <= max_assignable_rank <= rank:
        raise Validation("Роль не может назначать роли выше своего уровня")
    return title


def clean_grants(grants: dict[str, str], grantable: set[str]) -> dict[str, str]:
    bad = [k for k, v in grants.items() if k not in grantable or v not in (*EFFECTS, "default")]
    if bad:
        raise Validation(f"Неизвестные права или значения: {', '.join(bad)}")
    return {k: v for k, v in grants.items() if v in EFFECTS}


def widened(before: dict[str, str], grants: dict[str, str], mine: set[str]) -> set[str]:
    """Новая выдача и снятие запрета расширяют права, сохранение прежней выдачи допустимо."""
    after = {k: v for k, v in grants.items() if v in EFFECTS}
    return {k for k in before.keys() | after.keys() if k not in mine and (
        (after.get(k) == "allow" and before.get(k) != "allow")
        or (before.get(k) == "deny" and after.get(k) != "deny"))}


def membership_widened(grants: Iterable[tuple[str, str]], mine: set[str],
                       added: set[int], removed: set[int]) -> set[str]:
    """Вошедший получает разрешения группы, вышедший теряет её запреты."""
    return {key for key, effect in grants if key not in mine and (
        (effect == "allow" and added) or (effect == "deny" and removed))}
