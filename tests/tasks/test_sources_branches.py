"""Ветви источников задач (tasks/application/sources.py): гость вне доступа
принципала — отказ."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import Forbidden
from app.core.identity import User
from app.modules.tasks.application import sources
from app.modules.tasks.application.schemas import TaskSourceIn


@pytest.fixture()
def employee(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "ivanov")), None)


def test_guest_outside_access_is_forbidden(db, employee):
    with pytest.raises(Forbidden, match="Нет доступа к гостю"):
        sources.validate_source(db, employee, TaskSourceIn(kind="guest", guest_id=10**9))
