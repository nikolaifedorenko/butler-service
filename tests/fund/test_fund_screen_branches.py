"""Ветви экрана фонда (fund/application/fund_screen.py): версия по номеру — 404,
черновик без базовой версии — пустой дифф.

Строка «версия снимка не найдена» в ветке date недостижима по построению: fund_at
читает снимок из опубликованных версий, запись о версии присутствует — ветвь
остаётся защитной."""
from __future__ import annotations

from dataclasses import asdict
from types import SimpleNamespace

import pytest

from app.core.errors import NotFound
from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.application import fund_screen


def test_snapshot_unknown_version_is_not_found(db):
    with pytest.raises(NotFound, match="Версии фонда нет"):
        fund_screen.snapshot(db, None, 10**9)


def test_draft_diff_without_base_returns_empty_diff(db, monkeypatch):
    """Свежий черновик без базовой версии: дифф — значения по умолчанию."""
    monkeypatch.setattr(fd, "current_draft", lambda _db: SimpleNamespace(base_version_id=None))
    assert fund_screen.draft_diff(db) == asdict(fd.FundDiff())
