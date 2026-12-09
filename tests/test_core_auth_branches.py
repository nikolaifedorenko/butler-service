"""Ветви Principal (core/auth.py): менеджерская роль определяется по роли пользователя."""
from __future__ import annotations

from sqlalchemy import select

from app.core.auth import Principal
from app.core.identity import User


def test_is_manager_for_manager_and_employee(db):
    manager = db.scalar(select(User).where(User.username == "smirnov"))
    employee = db.scalar(select(User).where(User.username == "ivanov"))
    assert Principal(manager, None).is_manager is True
    assert Principal(employee, None).is_manager is False
