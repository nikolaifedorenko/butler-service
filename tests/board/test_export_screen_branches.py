"""Ветви экрана выгрузки (board/application/export_screen.py): обезличенная выгрузка
без права занятости/просмотра — отказ."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest

from app.core.auth import Principal
from app.core.errors import Forbidden
from app.core.identity import Role, User
from app.modules.board.application import export_screen
from app.modules.board.interface import readers


def test_anon_export_requires_any_view_permission(db):
    if db.get(Role, "no_stays_view") is None:
        db.add(Role(code="no_stays_view", title="Без размещения", rank=1,
                    max_assignable_rank=-1, builtin=False))
        db.flush()
    user = User(username="nex_" + uuid.uuid4().hex[:8], password_hash="x", role="no_stays_view")
    db.add(user)
    db.flush()
    try:
        with pytest.raises(Forbidden, match="Недостаточно прав"):
            export_screen.export(db, readers.export(db), Principal(user, None), dt.date(2029, 3, 1), dt.date(2029, 3, 7),
                                 "anon")
    finally:
        db.rollback()
