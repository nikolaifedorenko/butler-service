"""Порт для создания пароля учётной записи и проверки его длины."""
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class PasswordWriter:
    minimum: int
    hash: Callable[[str], str]
    initial: Callable[[], str]


@dataclass(frozen=True)
class PasswordPolicy:
    min_length: int = 12
    require_lower: bool = False
    require_upper: bool = False
    require_digit: bool = False
    require_special: bool = False
    history_count: int = 0
    max_age_days: int | None = None
