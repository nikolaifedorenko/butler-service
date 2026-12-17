import string
from datetime import datetime

from app.core.errors import Validation
from app.core.passwords import PasswordPolicy


def validate_login(password: str) -> None:
    if any(not " " <= c <= "~" for c in password):
        raise Validation("Переключите раскладку на английскую")


def validate_new(password: str, policy: PasswordPolicy) -> None:
    validate_login(password)
    if not policy.min_length <= len(password) <= 128:
        raise Validation(f"Длина пароля от {policy.min_length} до 128 символов")
    for required, chars, label in (
        (policy.require_lower, string.ascii_lowercase, "строчную букву"),
        (policy.require_upper, string.ascii_uppercase, "заглавную букву"),
        (policy.require_digit, string.digits, "цифру"),
        (policy.require_special, string.punctuation, "спецсимвол"),
    ):
        if required and not set(chars).intersection(password):
            raise Validation(f"Добавьте в пароль {label}")


def is_expired(changed_at: datetime, now: datetime, policy: PasswordPolicy) -> bool:
    return policy.max_age_days is not None and (now - changed_at).days >= policy.max_age_days
