import re
from datetime import datetime
from typing import Protocol

from app.core.errors import Validation


class PasswordPolicy(Protocol):
    @property
    def min_length(self) -> int: ...
    @property
    def require_lower(self) -> bool: ...
    @property
    def require_upper(self) -> bool: ...
    @property
    def require_digit(self) -> bool: ...
    @property
    def require_special(self) -> bool: ...
    @property
    def max_age_days(self) -> int | None: ...


def validate_login(password: str) -> None:
    if any(not " " <= c <= "~" for c in password):
        raise Validation("Переключите раскладку на английскую")


def validate_new(password: str, policy: PasswordPolicy) -> None:
    validate_login(password)
    if len(password) < policy.min_length:
        raise Validation(f"Пароль слишком короткий (минимум {policy.min_length} символов)")
    if len(password) > 128:
        raise Validation(f"Длина пароля от {policy.min_length} до 128 символов")
    for required, chars, label in (
        (policy.require_lower, "[a-z]", "строчную букву"),
        (policy.require_upper, "[A-Z]", "заглавную букву"),
        (policy.require_digit, "[0-9]", "цифру"),
        (policy.require_special, "[^a-zA-Z0-9 ]", "спецсимвол"),
    ):
        if required and not re.search(chars, password):
            raise Validation(f"Добавьте в пароль {label}")


def is_expired(changed_at: datetime, now: datetime, policy: PasswordPolicy) -> bool:
    return policy.max_age_days is not None and (now - changed_at).days >= policy.max_age_days
