"""Ветви экрана размещения (board/application/view_screen.py): карточки
несуществующих брони и гостя — 404."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import NotFound
from app.core.identity import User
from app.modules.board.application import view_screen
from app.modules.board.interface import readers


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def test_reservation_card_unknown_is_not_found(db, admin):
    from app.modules.stays.adapters.duty_timesheet import TimesheetDuty

    with pytest.raises(NotFound):
        view_screen.reservation_card(db, admin, 10**9, TimesheetDuty(db))


def test_guest_card_unknown_is_not_found(db, admin):
    with pytest.raises(NotFound, match="Гость не найден"):
        view_screen.guest_card(readers.guests(db), admin, 10**9)
