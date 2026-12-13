"""Ветви экрана списка броней (board/application/booking_screen.py): без уровня
«с фамилиями» доступ запрещён."""
from __future__ import annotations

import uuid

import pytest

from app.core.auth import Principal
from app.core.errors import Forbidden
from app.core.identity import Role, User
from app.modules.board.application import booking_screen
from app.modules.board.interface import readers


def test_booking_list_requires_names_level(db):
    if db.get(Role, "no_stays_view") is None:
        db.add(Role(code="no_stays_view", title="Без размещения", rank=1,
                    max_assignable_rank=-1, builtin=False))
        db.flush()
    user = User(username="nbk_" + uuid.uuid4().hex[:8], password_hash="x", role="no_stays_view")
    db.add(user)
    db.flush()
    try:
        with pytest.raises(Forbidden, match="Шахматки с фамилиями"):
            booking_screen._access(readers.bookings(db), Principal(user, None))
    finally:
        db.rollback()
