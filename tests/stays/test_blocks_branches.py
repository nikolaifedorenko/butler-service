"""Ветви блоков (stays/application/blocks.py): слишком длинный блок, «не найдено»,
помощник «заполнить» (ночи наоборот, остаток вне диапазона), карточка несуществующего
блока, отказы параметров списка, пустой набор сеток в кодах категорий."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import delete

from app.modules.stays.adapters.orm import Block, BlockNight
from app.modules.stays.application import blocks
from app.modules.stays.application.blocks import BlockInvalid, BlockNotFound, BlockQuery
from app.modules.stays.application.view_filters import ViewError
from app.modules.stays.interface._ops import availability

DAY = dt.date(2029, 3, 10)
BAD_ID = 10**9 + 7


def _data(**kw) -> dict:
    base = {"title": "Блок тест", "start": DAY, "end": DAY + dt.timedelta(days=3), "grid": {}}
    base.update(kw)
    return base


def test_save_rejects_too_long_block(db):
    with pytest.raises(BlockInvalid, match="не длиннее"):
        blocks.save_block(availability(db), _data(end=DAY + dt.timedelta(days=400)), None)


def test_save_unknown_block(db):
    with pytest.raises(BlockNotFound, match="Блок не найден"):
        blocks.save_block(availability(db), _data(grid=None, version=1), BAD_ID)


def _block(db) -> Block:
    b = Block(title="Блок ветки", start=DAY, end=DAY + dt.timedelta(days=5))
    db.add(b)
    db.commit()
    return b


def _drop(db, b: Block) -> None:
    db.rollback()
    db.execute(delete(BlockNight).where(BlockNight.block_id == b.id))
    db.execute(delete(Block).where(Block.id == b.id))
    db.commit()


def test_set_nights_rejects_inverted_range(db):
    b = _block(db)
    try:
        with pytest.raises(BlockInvalid, match="раньше первой"):
            blocks.set_nights(availability(db), b.id, b.version, 1, DAY + dt.timedelta(days=2), DAY, 1)
    finally:
        _drop(db, b)


def test_set_nights_rejects_bad_quantity(db):
    b = _block(db)
    try:
        with pytest.raises(BlockInvalid, match="от 0 до"):
            blocks.set_nights(availability(db), b.id, b.version, 1, DAY, DAY, 600)
    finally:
        _drop(db, b)


def test_block_card_missing(db):
    with pytest.raises(LookupError, match="Блок не найден"):
        blocks.block_card(availability(db), BAD_ID)


def test_query_rejects_bad_params():
    with pytest.raises(ViewError, match="парой first и last"):
        BlockQuery(first=DAY)
    with pytest.raises(ViewError, match="раньше начала"):
        BlockQuery(first=DAY + dt.timedelta(days=3), last=DAY)
    with pytest.raises(ViewError, match="Неизвестная колонка"):
        BlockQuery(sort="nope")
    with pytest.raises(ViewError, match="asc или desc"):
        BlockQuery(dir="up")
    with pytest.raises(ViewError, match="limit"):
        BlockQuery(limit=0)


def test_codes_empty_grids(db):
    assert blocks._codes(availability(db), {}, []) == {}
