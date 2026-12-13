"""Ветви источников задач (tasks/application/sources.py): гость вне доступа
принципала — отказ."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import Forbidden, NotFound
from app.core.identity import User
from app.modules.tasks.adapters.store import SqlTaskStore
from app.modules.tasks.application import sources
from app.modules.tasks.application.schemas import TaskSourceIn


@pytest.fixture()
def employee(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "ivanov")), None)


@pytest.fixture()
def viewer(db) -> Principal:
    """Принципал с правом stays.view: доступ к броням — по входным id, без проверки базы."""
    return Principal(db.scalar(select(User).where(User.username == "ivanov")), None,
                     gate_permissions={"stays.view"})


def test_guest_outside_access_is_forbidden(db, employee):
    with pytest.raises(Forbidden, match="Нет доступа к гостю"):
        sources.validate_source(SqlTaskStore(db), employee, TaskSourceIn(kind="guest", guest_id=10**9))


def test_reservation_missing_in_db_is_not_found(db, viewer):
    """Доступ по праву stays.view не зависит от существования записи: фильтр
    пропускает любой id, отсутствие брони в базе ловит NotFound (sources.py:72-73)."""
    with pytest.raises(NotFound, match="Бронь не найдена"):
        sources.validate_source(SqlTaskStore(db), viewer,
                                TaskSourceIn(kind="reservation", reservation_id=10**9))
