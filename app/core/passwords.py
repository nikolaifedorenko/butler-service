"""Порт для создания пароля учётной записи и проверки его длины."""
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class PasswordWriter:
    minimum: int
    hash: Callable[[str], str]
    initial: Callable[[], str]
