from datetime import datetime, timedelta

from app.core.errors import Conflict


def valid(current: int, issued: int, expires: datetime, now: datetime) -> bool:
    return current == issued and expires > now


def installation_required(exists: bool, password: str | None) -> bool:
    if (exists and password is not None) or (not exists and not password):
        raise Conflict("Если у вас уже есть пароль, оставьте поле пустым. Для новой записи задайте пароль.")
    return not exists


def invitation_until(now: datetime) -> datetime:
    return now + timedelta(hours=24)
