"""Ветви проверок доступа батлера к профилям гостей (stays/application/guest_access.py):
отсутствующая связь пропускается, учётная запись без карточки сотрудника отклоняется
на правке связи, раздел «Гости» целиком — только с правом профилей."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import Forbidden
from app.core.identity import User
from app.modules.guests.application.catalog import Guest, GuestLink
from app.modules.stays.application import guest_access as ga
from app.modules.stays.application import guest_edit, mine


def _principal(db, username: str) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == username)), None)


def test_own_link_missing_link_passes_silently(db):
    """Связи нет — ответ даст сама операция, проверка доступа молчит."""
    assert ga.own_link(guest_edit.guest_readers(db).access, _principal(db, "admin"), 10**9) is None


def test_own_link_without_employee_is_forbidden(db):
    """Учётная запись без карточки сотрудника: правка чужой связи — отказ."""
    a = Guest(last_name="СвязьА", search_text="la")
    b = Guest(last_name="СвязьБ", search_text="lb")
    db.add_all([a, b])
    db.flush()
    link = GuestLink(guest_a_id=a.id, guest_b_id=b.id, kind="friend", former=False)
    db.add(link)
    user = User(username="noemp_" + uuid.uuid4().hex[:8], password_hash="x")
    db.add(user)
    db.flush()
    try:
        with pytest.raises(mine.MineForbidden, match="не ведёте ни одного из них"):
            ga.own_link(guest_edit.guest_readers(db).access, Principal(user, None), link.id)
    finally:
        db.rollback()


def test_require_full_without_permission_is_forbidden(db):
    """Раздел «Гости» без права «Профили гостей целиком» — отказ."""
    with pytest.raises(Forbidden, match="Профили гостей целиком"):
        ga.require_full(SimpleNamespace())
