"""Модели запросов и ответов входа и экрана «Права доступа»."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.schemas import ApiModel

from ..domain.transfer import Participant, TransferRequest

# ── вход: запросы ────────────────────────────────────────────────────────────


class LoginIn(BaseModel):
    username: str
    password: str


class ChangePasswordIn(BaseModel):
    old_password: str
    new_password: str


class ImpersonateIn(BaseModel):
    employee_id: int


# ── вход: ответы ─────────────────────────────────────────────────────────────


class UserOut(ApiModel):
    """Вошедший пользователь; при входе «как сотрудник» — сотрудник, глазами которого смотрят."""

    id: int
    username: str
    role: str
    name: str
    employee_id: int | None
    impersonated: bool


class AuthContextOut(ApiModel):
    """Отпечаток действующей сессии для сравнения в браузере."""

    auth_context: str


class SessionOut(AuthContextOut):
    ok: bool = True
    user: UserOut


class PasswordChangedOut(AuthContextOut):
    ok: bool = True


class RoleTitleOut(ApiModel):
    code: str
    title: str


class TodayPlanOut(ApiModel):
    """План сотрудника на сегодня."""

    date: str
    shift: dict[str, Any] | None  # отрезок Графика; нет — выходной
    planned_start: str | None
    planned_end: str | None
    expected: list[list[str]]  # отрезки «с — по», в которые ждут на работе


class MeOut(AuthContextOut):
    user: UserOut
    server_time_local: str  # местное время объекта в ISO без смещения
    today: TodayPlanOut | None  # нет у учётной записи без сотрудника
    permissions: list[str]
    roles: list[RoleTitleOut]
    assignable_roles: list[str]  # роли, которые пользователь может назначать
    menu: list[dict[str, Any]]  # пункты меню по правам — из манифестов модулей
    settings_screens: list[dict[str, Any]]


# ── права: ответы ────────────────────────────────────────────────────────────


class RoleOut(ApiModel):
    role: str
    title: str
    rank: int  # уровень роли в иерархии
    max_assignable_rank: int  # до какого уровня её обладатель управляет учётными записями
    builtin: bool
    users: int
    defaults: list[str]  # права встроенной роли по умолчанию
    overrides: dict[str, str]  # право → allow | deny
    effective: list[str]


class GroupOut(ApiModel):
    id: int
    name: str
    description: str
    members: list[int]
    grants: dict[str, str]


class AccessUserOut(ApiModel):
    id: int
    username: str
    role: str
    active: bool
    name: str
    groups: list[int]
    grants: dict[str, str]
    effective: list[str]


class AccessCatalogOut(ApiModel):
    permissions: list[dict[str, Any]]  # каталог прав из манифестов модулей
    roles: list[RoleOut]
    groups: list[GroupOut]
    users: list[AccessUserOut]


class RoleCreatedOut(ApiModel):
    ok: bool = True
    role: str


class GroupCreatedOut(ApiModel):
    id: int


class FactorIn(BaseModel, extra="forbid"):
    code: str = Field(min_length=1, max_length=128)


class FactorPasswordIn(BaseModel, extra="forbid"):
    new_password: str = Field(min_length=1)


class LoginStep(ApiModel):
    next: Literal["verify", "activate"]


class FactorStatus(ApiModel):
    next: Literal["verify", "activate", "setup", "change_password"]


class SetupOut(ApiModel):
    manual_key: str
    qr_svg: str


class BackupOut(ApiModel):
    backup_codes: list[str]


class ConfirmOut(ApiModel):
    next: Literal["login"]
    backup_codes: list[str] | None = None


class PasswordStep(ApiModel):
    next: Literal["change_password"]


class SessionChoice(ApiModel):
    id: int
    created_at: datetime
    expires_at: datetime
    last_activity_at: datetime
    current: bool
    impersonated: bool


class ChooseSession(ApiModel):
    next: Literal["choose_session"]
    sessions: list[SessionChoice]
class PasswordPolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    min_length: int = Field(ge=1, le=128)
    require_lower: bool
    require_upper: bool
    require_digit: bool
    require_special: bool
    history_count: int = Field(ge=0, le=2147483647)
    max_age_days: int | None = Field(ge=1, le=2147483647)


class PasswordPolicyOut(PasswordPolicyIn):
    pass


class TransferIn(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    source_id: int = Field(gt=0)
    recipient_id: int = Field(gt=0)
    action: Literal["copy", "transfer"]
    keys: list[str]

    def selection(self) -> TransferRequest:
        return TransferRequest(self.source_id, self.recipient_id, self.action, tuple(self.keys))


class TransferApplyIn(TransferIn):
    revision: str
    confirmed: list[str]


class TransferPreviewOut(ApiModel):
    revision: str
    source: Participant
    recipient: Participant
    source_after: dict[str, str]
    recipient_after: dict[str, str]
    source_effective: list[str]
    recipient_effective: list[str]
    origins: dict[str, dict[str, dict[str, str]]]
    confirmations: list[str]
    remaining: dict[str, list[str]]
