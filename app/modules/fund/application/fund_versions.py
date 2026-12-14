"""Прежняя точка чтения фонда для вызывающих сценариев с открытой сессией.

Данные загружает адаптер через VersionReader. Экраны фонда получают порт напрямую.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from sqlalchemy.orm import Session

from ..domain.snapshots import (
    INITIAL_DATE,
    CategoryInfo,
    FundSnapshot,
    GroupInfo,
    UnitInfo,
    boundary_pos,
    fund_day,
)
from ..ports.read import VersionReader
from .timeline import FundTimeline, snapshot_on, timeline

__all__ = [
    "INITIAL_DATE", "CategoryInfo", "FundSnapshot", "FundTimeline", "GroupInfo", "UnitInfo",
    "boundary_pos", "category_exists", "fund_day", "fund_for", "fund_for_stays", "fund_on",
    "set_version_reader", "snapshot_of", "unit_exists", "version_cuts",
]

_version_reader: Callable[[Session], VersionReader]


def set_version_reader(factory: Callable[[Session], VersionReader]) -> None:
    global _version_reader
    _version_reader = factory


def fund_for_stays(db: Session, first_check_in: dt.date, last: dt.date) -> FundTimeline:
    """Фонд для частей броней с заездами от first_check_in: с дня до него — утро заезда
    (ранний заезд в день версии) принадлежит предыдущей версии, и её граница — в boundaries()."""
    return fund_for(db, first_check_in - dt.timedelta(days=1), last)


def version_cuts(db: Session, window: tuple[dt.date, dt.date] | None = None) -> list[int]:
    """Границы опубликованных версий (позиции половинок). При чтении выбранных броней
    достаточно интервала их проживания: индексы частей тогда совпадают с распределением."""
    return [boundary_pos(day) for day in _version_reader(db).boundaries(window)]


def fund_for(db: Session, first: dt.date, last: dt.date) -> FundTimeline:
    return timeline(_version_reader(db), first, last)


def fund_on(db: Session, day: dt.date) -> FundSnapshot:
    return snapshot_on(_version_reader(db), day)


def snapshot_of(db: Session, version_id: int) -> FundSnapshot:
    return _version_reader(db).snapshot(version_id)


def category_exists(db: Session, category_id: int) -> bool:
    return _version_reader(db).category_exists(category_id)


def unit_exists(db: Session, unit_id: int) -> bool:
    return _version_reader(db).unit_exists(unit_id)
