"""Идентичность и гранты прав: User, группы доступа, гранты (ядро, R5).

Перенесено из app/models/directory.py (User) и app/models/access.py (гранты)
в фазе C1: эти таблицы — фундамент аутентификации и прав, их
используют core.auth и core.permissions, поэтому модели живут в core.
Управление грантами (интерфейс «Права доступа») — модуль access (этап C4),
он импортирует эти модели из core (направление «модуль → core» разрешено).

Обратной связи User.employee НЕТ: core не знает
модули — сотрудник пользователя находится запросом Employee.user_id (см.
access, employees); односторонняя связь Employee.user живёт в модуле employees.
Реестр моделей — bootstrap/registry.ensure_models() (гарантирует регистрацию
всех таблиц до конфигурации мапперов).
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .moment import Moment
from .roles import ROLE_EMPLOYEE
from .time import now


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(256))
    password_changed_at: Mapped[dt.datetime] = mapped_column(Moment, default=now)
    role: Mapped[str] = mapped_column(String(20), default=ROLE_EMPLOYEE)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(Moment, default=now)


class UserSession(Base):
    """Сессия входа (ADR-0013, раздел 8): случайный токен в cookie, здесь — его SHA-256. Отзыв —
    удалением записи. employee_id — чьими глазами смотрит пользователь (свой сотрудник либо тот,
    «как» кто он вошёл); impersonated — режим «как сотрудник»."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    impersonated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(Moment, default=now)
    factor_verified_at: Mapped[dt.datetime | None] = mapped_column(Moment)
    last_activity_at: Mapped[dt.datetime] = mapped_column(Moment, default=now)
    expires_at: Mapped[dt.datetime] = mapped_column(Moment, index=True)



class AccessGroup(Base):
    """Группа прав доступа (произвольная: «Старшие смены», «Бухгалтерия» …)."""

    __tablename__ = "access_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[dt.datetime] = mapped_column(Moment, default=now)


class AccessGroupMember(Base):
    __tablename__ = "access_group_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_access_member"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("access_groups.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)


class AccessGrant(Base):
    """Право: для группы ИЛИ для пользователя; effect allow/deny. Индивидуальное — сильнее группового."""

    __tablename__ = "access_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("access_groups.id"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(20), default="")       # переопределение базовой роли
    permission: Mapped[str] = mapped_column(String(48))
    effect: Mapped[str] = mapped_column(String(8), default="allow")  # allow | deny


class LoginAttempt(Base):
    """Неудачная попытка входа: лимит общий для всех
    воркеров и контейнеров, а не словарь в памяти каждого. key — «ip:<адрес>|user:<логин>»."""

    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), index=True)
    ts: Mapped[dt.datetime] = mapped_column(Moment, default=now, index=True)


class Role(Base):
    """Роль пользователя как данные: встроенные четыре и свои.

    rank — уровень роли; max_assignable_rank — до какого уровня её обладатель управляет
    учётками и назначает роли (-1 — никого). Права роли — гранты AccessGrant(role=code)
    поверх прав по умолчанию из манифестов (у своей роли умолчаний нет)."""

    __tablename__ = "roles"

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    title: Mapped[str] = mapped_column(String(80))
    rank: Mapped[int] = mapped_column(Integer)
    max_assignable_rank: Mapped[int] = mapped_column(Integer)
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)


class SecurityContact(Base):
    __tablename__ = "security_contacts"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    channel: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[int]
    value: Mapped[str | None]
    verified_at: Mapped[dt.datetime | None] = mapped_column(Moment)
    approved_at: Mapped[dt.datetime | None] = mapped_column(Moment)


Index("uq_verified_contact", SecurityContact.channel, SecurityContact.value, unique=True,
      postgresql_where=SecurityContact.verified_at.is_not(None))


class SecurityGrant(Base):
    __tablename__ = "security_grants"

    digest: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str]
    version: Mapped[int] = mapped_column(default=0)
    expires_at: Mapped[dt.datetime] = mapped_column(Moment)
    code_hash: Mapped[str | None]
    code_until: Mapped[dt.datetime | None] = mapped_column(Moment)
    personal: Mapped[bool] = mapped_column(default=False)


class SecurityLimits(Base):
    __tablename__ = "security_limits"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    hours: Mapped[int]
    idle_minutes: Mapped[int | None]
    devices: Mapped[int | None]
    pair_attempts: Mapped[int]
    ip_attempts: Mapped[int]
    code_attempts: Mapped[int]


class UserFactor(Base):
    __tablename__ = "user_factors"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    secret: Mapped[str]
    last_step: Mapped[int | None]


class FactorChallenge(Base):
    __tablename__ = "factor_challenges"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str]
    role: Mapped[str]
    expires_at: Mapped[dt.datetime] = mapped_column(Moment)
    candidate: Mapped[str | None]


class FactorAttempt(Base):
    __tablename__ = "factor_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str]
    ts: Mapped[dt.datetime] = mapped_column(Moment)


class FactorBackupCode(Base):
    __tablename__ = "factor_backup_codes"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    digest: Mapped[str] = mapped_column(primary_key=True)


class OwnerRecovery(Base):
    __tablename__ = "owner_recovery"
    __table_args__ = (CheckConstraint("id = 1"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=1)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    digest: Mapped[str | None]
    activated: Mapped[bool] = mapped_column(default=False)


class PasswordPolicyRow(Base):
    __tablename__ = "password_policy"
    __table_args__ = (CheckConstraint("id = 1"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    min_length: Mapped[int]
    require_lower: Mapped[bool]
    require_upper: Mapped[bool]
    require_digit: Mapped[bool]
    require_special: Mapped[bool]
    history_count: Mapped[int]
    max_age_days: Mapped[int | None]


class PasswordHistory(Base):
    __tablename__ = "password_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    replaced_at: Mapped[dt.datetime] = mapped_column(Moment)
