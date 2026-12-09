"""Ветви версий фонда (fund/application/fund_versions.py): снимок несуществующей
версии — LookupError; версия без категорий в выборке фонда — пропуск строки."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import delete

from app.modules.fund.application import fund_versions as fv
from app.modules.fund.application.catalog import FundVersion


def test_snapshot_of_unknown_version_is_lookup_error(db):
    with pytest.raises(LookupError, match="версия фонда"):
        fv.snapshot_of(db, 10**9)


def test_fund_for_skips_version_without_categories(db):
    """Опубликованная версия без единой категории: читается, категории не добавляются."""
    version = FundVersion(valid_from=dt.date(2031, 1, 1), status="published", rev=99, note="пустая")
    db.add(version)
    db.flush()
    try:
        timeline = fv.fund_for(db, dt.date(2031, 1, 1), dt.date(2031, 1, 31))
        assert timeline.parts and timeline.parts[-1][1].version_id == version.id
        assert not timeline.parts[-1][1].categories
    finally:
        db.rollback()
        db.execute(delete(FundVersion).where(FundVersion.rev == 99))
        db.commit()
