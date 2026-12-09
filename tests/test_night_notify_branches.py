"""Ветви ручной отправки недостатков смены (night/application/night_notify.py):
режим отправки — только all или selected; отказ до очереди и пометок позиций.

Проверки «группа не содержит ни одного sendable» (preview_messages, _queue_defects)
и «очередь группы пуста» (_queue_defects) недостижимы по построению: _selected
отдаёт только sendable-позиции, group_by_service собирает группы ровно из переданных
строк (sendable у каждой группы есть), а непустые channels без problems гарантируют
хотя бы один target у queue_group — остаются защитными."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.errors import Validation
from app.core.identity import User
from app.modules.night.application import night_notify
from tests.test_night_dispatch import channels  # noqa: F401 — фикстура pytest


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def test_dispatch_rejects_unknown_mode(db, admin, open_shift, channels):  # noqa: F811
    """Режим отправки вне all/selected — отказ валидации до очереди: журнал не меняется."""
    with open_shift() as rep:
        before = night_notify.report_journal(db, rep.id)
        with pytest.raises(Validation, match="Режим отправки"):
            night_notify.dispatch_defects(db, admin, rep.id, mode="everything")
        assert night_notify.report_journal(db, rep.id) == before
