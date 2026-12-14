"""Ветви экрана фонда: неизвестный номер версии и черновик без базовой версии."""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict

import pytest
from sqlalchemy import select

from app.core.errors import NotFound
from app.modules.fund.adapters.orm import FundVersion
from app.modules.fund.adapters.read import SqlFundReader
from app.modules.fund.application import fund_screen
from app.modules.fund.domain.snapshots import FundDiff


def test_snapshot_unknown_version_is_not_found(db):
    with pytest.raises(NotFound, match="Версии фонда нет"):
        fund_screen.snapshot(SqlFundReader(db), None, 10**9)


def test_draft_diff_without_base_returns_empty_diff(db):
    """Свежий черновик без базовой версии: дифф — значения по умолчанию."""
    draft = db.scalar(select(FundVersion).where(FundVersion.status == "draft"))
    if draft is None:
        draft = FundVersion(valid_from=dt.date(2032, 7, 1), status="draft")
        db.add(draft)
    draft.base_version_id = None
    db.flush()
    try:
        assert fund_screen.draft_diff(SqlFundReader(db)) == asdict(FundDiff())
    finally:
        db.rollback()
