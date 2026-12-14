"""Ветви ночных проверок (night/application/checks.py): без активных зон — пусто."""
from __future__ import annotations

from sqlalchemy import update

from app.modules.night.adapters.dictionaries import SqlDictionaryStore
from app.modules.night.adapters.orm import NightZone
from app.modules.night.application import checks


def test_overview_checks_without_zones_is_empty(db):
    db.execute(update(NightZone).values(active=False))
    db.flush()
    try:
        assert checks.overview_checks(SqlDictionaryStore(db)) == []
    finally:
        db.rollback()
