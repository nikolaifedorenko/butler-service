"""Блоки (часть 2 §3.2, §6, §7): сетка «категория × ночь → остаток», помощник «заполнить» и быстрая правка.

Список и карточку видят все уровни (персональных данных в блоках нет); запись — ``stays.edit``,
с предпросмотром, версией (409) и журналом «было → стало».
"""
from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, Field, field_validator

from app.core.errors import NotFound
from app.core.principal import Principal
from app.modules.fund.application.fund import changes

from ..ports.availability import Block
from ..ports.duty import DutyPort
from . import blocks
from .availability import Availability
from .preview import Window, change_window
from .previewed import run_previewed


def _sane(v: dt.date) -> dt.date:
    if not dt.date(2000, 1, 1) <= v <= dt.date(2200, 12, 31):
        raise ValueError("дата вне допустимого диапазона 2000–2200")
    return v


class BlockIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    start: dt.date
    end: dt.date
    grid: dict[int, dict[dt.date, int]] = {}         # категория → ночь → остаток (целиком)

    _dates = field_validator("start", "end")(_sane)


class BlockPut(BlockIn):
    # не передана — прежняя сетка, ночи вне дат уходят; правке разрешено «не передано» (None), созданию — нет
    grid: dict[int, dict[dt.date, int]] | None = None   # type: ignore[assignment]
    version: int


class NightsIn(BaseModel):
    version: int
    category_id: int
    first: dt.date                                   # первая и последняя ночи включительно
    last: dt.date
    quantity: int = Field(ge=0, le=blocks.MAX_QUANTITY)      # 0 — убрать ночи
    _dates = field_validator("first", "last")(_sane)


def _found(resources: Availability, bid: int) -> Block:
    b = resources.store.block(bid, refresh=True)
    if b is None:
        raise NotFound("Блок не найден")
    return b


def _audit(resources: Availability, principal: Principal, bid: int, before: dict, after: dict) -> None:
    resources.store.audit(principal, "stays_block", f"block:{bid}", {"diff": changes(before, after)})


def _may_overbook(principal: Principal) -> bool:
    return "stays.overbook" in principal.gate_permissions


def card(resources: Availability, bid: int) -> dict:
    _found(resources, bid)
    return blocks.block_card(resources, bid)


def save(resources: Availability, principal: Principal, payload: BlockIn, bid: int | None, *, preview_only: bool,
         duty: DutyPort | None = None) -> dict:
    """Создать блок (``bid`` пуст) или заменить; предпросмотр — тот же код с откатом."""
    new_range = (payload.start, max(payload.end - dt.timedelta(days=1), payload.start))

    def window() -> Window:
        if bid is None:
            return change_window(new_range)
        b = _found(resources, bid)
        return change_window(new_range, (b.start, b.end - dt.timedelta(days=1)))

    def operation():
        b, before, dropped = blocks.save_block(resources, payload.model_dump(), bid, principal.user.id)
        after = blocks.block_dict(resources, b)
        _audit(resources, principal, b.id, before, after)
        return {**after, "dropped": dropped}
    return run_previewed(resources.preview, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=duty)


def set_nights(resources: Availability, principal: Principal, bid: int, payload: NightsIn, *, preview_only: bool,
               duty: DutyPort | None = None) -> dict:
    def window() -> Window:
        _found(resources, bid)
        return change_window((payload.first, max(payload.last, payload.first)))

    def operation():
        b, before = blocks.set_nights(resources, bid, payload.version, payload.category_id, payload.first,
                                      payload.last, payload.quantity)
        after = blocks.block_dict(resources, b)
        _audit(resources, principal, bid, before, after)
        return {**after, "dropped": None}
    return run_previewed(resources.preview, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=duty)


def remove(resources: Availability, principal: Principal, bid: int, version: int, *, preview_only: bool,
           duty: DutyPort | None = None) -> dict:
    def window() -> Window:
        b = _found(resources, bid)
        return change_window((b.start, b.end - dt.timedelta(days=1)))

    def operation():
        before = blocks.delete_block(resources, bid, version)
        _audit(resources, principal, bid, before, {k: None for k in before})
        return {"id": bid, "deleted": True}
    return run_previewed(resources.preview, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=duty)
