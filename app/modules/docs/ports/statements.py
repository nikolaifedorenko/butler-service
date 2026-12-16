"""Контракты заявлений. Снимки данных не требуют открытой сессии."""
from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from app.core.principal import Principal


@dataclass(frozen=True)
class Kind:
    id: int
    code: str
    name: str
    text: str
    builtin: bool
    active: bool
    sort_order: int


@dataclass(frozen=True)
class EmployeeDetails:
    id: int
    full_name: str
    short_name: str
    full_name_genitive: str
    position: str
    tab_number: str
    schedule_group: str
    phone: str
    telegram: str
    email: str
    emergency_name: str
    emergency_phone: str
    nationality: str
    subdivision: str
    department_name: str


class TemplateSettings(Protocol):
    """Отсутствующий ключ не возвращается. Запись не завершает транзакцию вызывающего кода."""

    def template_values(self, keys: tuple[str, ...]) -> dict[str, str]: ...
    def write_template_values(self, values: dict[str, str]) -> None: ...


class KindLookup(Protocol):
    def kind_exists(self, code: str) -> bool: ...


class StatementStore(TemplateSettings, KindLookup, Protocol):
    """Виды, смены и аудит в одной транзакции. До изменения и удаления читаем вид по id."""

    def transaction(self) -> AbstractContextManager[None]: ...
    def flush(self) -> None: ...
    def audit(self, principal: Principal, action: str, code: str, payload: dict[str, object]) -> None: ...
    def kinds(self) -> list[Kind]: ...
    def by_code(self, code: str) -> Kind | None: ...
    def by_id(self, kind_id: int) -> Kind | None: ...
    def code_by_id(self, kind_id: int) -> str | None: ...
    def create(self, code: str, name: str, text: str) -> Kind: ...
    def update(self, kind: Kind) -> None: ...
    def clear_shifts(self, code: str) -> list[str]: ...
    def delete(self, kind_id: int) -> None: ...
    def employee(self, employee_id: int) -> EmployeeDetails | None: ...


@dataclass(frozen=True)
class TemplateInfo:
    filename: str
    size: int
    placeholders: list[str]


class TemplateFiles(Protocol):
    """Чтение ждёт конца правки. При исключении из edit восстанавливается прежний бланк."""

    def edit(self, code: str) -> AbstractContextManager[None]: ...
    def info(self, code: str) -> TemplateInfo | None: ...
    def save(self, code: str, data: bytes) -> TemplateInfo: ...
    def delete(self, code: str) -> bool: ...
    def fill(self, code: str, values: dict, fallback: str) -> bytes: ...


@dataclass(frozen=True)
class StatementResources:
    store: StatementStore
    files: TemplateFiles
