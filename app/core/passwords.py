"""Порт для создания пароля учётной записи и проверки его длины."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.core.operation import Commit


@dataclass(frozen=True)
class PasswordWriter:
    install: Callable[[Commit, int, str, datetime], None]
    expired: Callable[[Commit, int, datetime], bool]
    prepare: Callable[[Commit, str], str]
    validate_login: Callable[[str], None]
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
