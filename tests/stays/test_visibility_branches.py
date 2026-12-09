"""Ветви уровней видимости размещения (stays/application/visibility.py): без прав
на размещение уровня нет, и требуемый уровень — отказ."""
from __future__ import annotations

import uuid

import pytest

from app.core.auth import Principal
from app.core.errors import Forbidden
from app.core.identity import Role, User
from app.modules.stays.application import visibility


@pytest.fixture()
def no_perms(db) -> Principal:
    if db.get(Role, "no_stays_view") is None:
        db.add(Role(code="no_stays_view", title="Без размещения", rank=1,
                    max_assignable_rank=-1, builtin=False))
        db.flush()
    user = User(username="novis_" + uuid.uuid4().hex[:8], password_hash="x", role="no_stays_view")
    db.add(user)
    db.flush()
    return Principal(user, None)


def test_level_for_without_permissions_is_none(db, no_perms):
    assert visibility.level_for(db, no_perms) is None


def test_required_level_without_permissions_is_forbidden(db, no_perms):
    with pytest.raises(Forbidden, match="Нет права на просмотр размещения"):
        visibility.required_level(db, no_perms)
