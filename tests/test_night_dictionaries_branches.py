"""Ветви справочников ночного обхода: массовое создание и правки объектов, пункты объекта и
шаблона зоны, особенности, службы. Синтетические записи удаляются за собой; отчёт смены —
по образцу test_night_zones (фиксированная прошлая дата, время заморожено)."""
from __future__ import annotations

import datetime as dt
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict, NotFound, Rejected
from app.core.identity import User
from app.modules.night.adapters.dictionaries import SqlDictionaryStore
from app.modules.night.application import dictionaries as nd
from app.modules.night.application.catalog import (
    ChecklistItem,
    ChecklistOverride,
    NightArea,
    NightAreaSection,
    NightCheckItem,
    NightReport,
    NightZone,
    ZoneChecklistItem,
)
from app.modules.night.application.night import ensure_report
from app.modules.notify.application.catalog import ResponsibilityService

SHIFT_D = dt.date(2026, 5, 21)          # своя дата смены — не пересекается с test_night_zones


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


@contextmanager
def _smena(db, freeze, shift_d: dt.date = SHIFT_D):
    with freeze(f"{shift_d.isoformat()} 23:00:00"):
        rep = ensure_report(db, shift_d)
        assert rep is not None, "отчёт для идущей смены не создан"
        try:
            yield rep
        finally:
            for sec in list(db.scalars(select(NightAreaSection)
                                       .where(NightAreaSection.report_id == rep.id))):
                db.execute(delete(NightCheckItem).where(NightCheckItem.section_id == sec.id))
                db.delete(sec)
            fresh = db.get(NightReport, rep.id)
            if fresh is not None:
                db.delete(fresh)
            db.commit()


def _name(prefix: str) -> str:
    return f"{prefix} {uuid.uuid4().hex[:6]}"


def _zone(db, name: str | None = None) -> NightZone:
    zone = NightZone(name=name or _name("Зона"), sort_order=900)
    db.add(zone)
    db.commit()
    return zone


def _area(db, zone: NightZone | None = None, name: str | None = None) -> NightArea:
    area = NightArea(name=name or _name("Объект"), zone_id=zone.id if zone else None,
                     category=zone.name if zone else "", sort_order=900)
    db.add(area)
    db.commit()
    return area


def _drop(db, *rows) -> None:
    db.rollback()
    for row in rows:
        db.execute(delete(ChecklistOverride).where(ChecklistOverride.area_id == getattr(row, "id", -1)))
        db.execute(delete(type(row)).where(type(row).id == row.id))
    db.commit()


# ── объекты ──────────────────────────────────────────────────────────────────

def test_areas_bulk_validation_and_skip_existing(db, admin):
    with pytest.raises(Rejected, match="от 1 до 200"):
        nd.create_areas_bulk(SqlDictionaryStore(db), admin, nd.AreaBulkIn(prefix="Х", start=1, count=0))
    prefix = _name("Булк")
    first = _area(db, name=f"{prefix}1")
    try:
        created = nd.create_areas_bulk(SqlDictionaryStore(db), admin, nd.AreaBulkIn(prefix=prefix, start=1, count=2))
        assert created == 1                                   # занятое название пропущено
        names = set(db.scalars(select(NightArea.name).where(NightArea.name.like(f"{prefix}%"))))
        assert names == {f"{prefix}1", f"{prefix}2"}
    finally:
        _drop(db, first, *db.scalars(select(NightArea).where(NightArea.name == f"{prefix}2")))


def test_create_area_validation(db, admin):
    with pytest.raises(Rejected, match="Введите название области"):
        nd.create_area(SqlDictionaryStore(db), admin, nd.AreaIn(name="  "))
    area = _area(db)
    try:
        with pytest.raises(Conflict, match="уже есть"):
            nd.create_area(SqlDictionaryStore(db), admin, nd.AreaIn(name=area.name))
    finally:
        _drop(db, area)


def test_update_area_rename_and_zone_refresh(db, admin, freeze):
    zone = _zone(db)
    area = _area(db)                                          # пока без зоны
    other = _area(db)
    with _smena(db, freeze):
        with pytest.raises(Conflict, match="уже есть"):
            nd.update_area(SqlDictionaryStore(db), admin, other.id, nd.AreaIn(name=area.name))
        touched = nd.update_area(SqlDictionaryStore(db), admin, area.id,
                                 nd.AreaIn(name=area.name, zone_id=zone.id, sort_order=901))
        assert touched == 1                                   # свободный объект пересобран
        db.expire_all()
        sec = db.scalar(select(NightAreaSection).where(NightAreaSection.area_id == area.id))
        assert sec is not None
    _drop(db, area, other, zone)


def test_delete_area_without_section_in_open_report(db, admin, freeze):
    with _smena(db, freeze):
        late = _area(db)                                      # создан ПОСЛЕ отчёта — секции нет
        assert nd.delete_area(SqlDictionaryStore(db), admin, late.id) == 0
        _drop(db, late)


# ── свои пункты объекта ──────────────────────────────────────────────────────

def test_add_item_validation_and_open_section(db, admin, freeze):
    zone = _zone(db)
    area = _area(db, zone)
    item_id = None
    with _smena(db, freeze):
        with pytest.raises(Rejected, match="Введите текст пункта"):
            nd.add_item(SqlDictionaryStore(db), admin, area.id, nd.ItemIn(text="   "))
        out = nd.add_item(SqlDictionaryStore(db), admin, area.id, nd.ItemIn(text="Проверить окна"))
        item_id = out["id"]
        assert out["added_to_open_sections"] == 1
        db.expire_all()
        sec = db.scalar(select(NightAreaSection).where(NightAreaSection.area_id == area.id))
        texts = [ni.text for ni in db.scalars(select(NightCheckItem)
                                              .where(NightCheckItem.section_id == sec.id))]
        assert "Проверить окна" in texts
    # пункт чистится после teardown смены: его NightCheckItem живут в секциях отчёта
    db.execute(delete(ChecklistItem).where(ChecklistItem.id == item_id))
    db.commit()
    _drop(db, area, zone)


def test_item_not_found(db, admin):
    with pytest.raises(NotFound, match="Пункт не найден"):
        nd.update_item(SqlDictionaryStore(db), admin, 10 ** 9, nd.ItemIn(text="Х"))
    with pytest.raises(NotFound, match="Пункт не найден"):
        nd.delete_item(SqlDictionaryStore(db), admin, 10 ** 9)


def test_update_item_deactivation_removes_from_free_section(db, admin, freeze):
    zone = _zone(db)
    area = _area(db, zone)
    item = ChecklistItem(area_id=area.id, text="Старый пункт", sort_order=1)
    db.add(item)
    db.commit()
    with _smena(db, freeze):
        db.expire_all()
        sec = db.scalar(select(NightAreaSection).where(NightAreaSection.area_id == area.id))
        assert db.scalar(select(NightCheckItem).where(NightCheckItem.section_id == sec.id,
                                                      NightCheckItem.item_id == item.id)) is not None
        # правка активного пункта: текст уходит в открытую секцию, пункт остаётся
        nd.update_item(SqlDictionaryStore(db), admin, item.id, nd.ItemIn(text="Новый текст"))
        db.expire_all()
        ni = db.scalar(select(NightCheckItem).where(NightCheckItem.section_id == sec.id,
                                                    NightCheckItem.item_id == item.id))
        assert ni is not None and ni.text == "Новый текст"
        # выключение убирает пункт без отметок из свободной секции
        nd.update_item(SqlDictionaryStore(db), admin, item.id, nd.ItemIn(text="Новый текст", active=False))
        db.expire_all()
        assert db.scalar(select(NightCheckItem).where(NightCheckItem.section_id == sec.id,
                                                      NightCheckItem.item_id == item.id)) is None
    _drop(db, item, area, zone)


# ── зоны и шаблон ────────────────────────────────────────────────────────────

def test_update_zone_validation_and_rename(db, admin, freeze):
    zone = _zone(db)
    other = _zone(db)
    area = _area(db, zone)
    with _smena(db, freeze):
        with pytest.raises(Rejected, match="Введите название зоны"):
            nd.update_zone(SqlDictionaryStore(db), admin, zone.id, nd.ZoneIn(name="  "))
        with pytest.raises(Conflict, match="уже есть"):
            nd.update_zone(SqlDictionaryStore(db), admin, zone.id, nd.ZoneIn(name=other.name))
        new_name = _name("Зона новая")
        nd.update_zone(SqlDictionaryStore(db), admin, zone.id, nd.ZoneIn(name=new_name))
        db.expire_all()
        sec = db.scalar(select(NightAreaSection).where(NightAreaSection.area_id == area.id))
        assert sec.zone_name == new_name                      # открытая смена видит новое название
    _drop(db, area, zone, other)


def test_zone_item_validation_and_not_found(db, admin):
    zone = _zone(db)
    try:
        with pytest.raises(Rejected, match="Введите текст пункта"):
            nd.add_zone_item(SqlDictionaryStore(db), admin, zone.id, nd.ItemIn(text=" "))
        with pytest.raises(NotFound, match="Пункт не найден"):
            nd.update_zone_item(SqlDictionaryStore(db), admin, 10 ** 9, nd.ItemIn(text="Х"))
        with pytest.raises(NotFound, match="Пункт не найден"):
            nd.delete_zone_item(SqlDictionaryStore(db), admin, 10 ** 9)
    finally:
        _drop(db, zone)


def test_area_checklist_without_zone(db, admin):
    area = _area(db)
    try:
        out = nd.area_checklist(SqlDictionaryStore(db), area.id)
        assert out["zone_items"] == [] and out["area"]["zone_id"] is None
    finally:
        _drop(db, area)


def test_override_clear_and_reset_paths(db, admin):
    zone = _zone(db)
    area = _area(db, zone)
    item = ZoneChecklistItem(zone_id=zone.id, text="Пункт шаблона", sort_order=1)
    db.add(item)
    db.commit()
    try:
        with pytest.raises(NotFound, match="Пункт шаблона зоны не найден"):
            nd.set_override(SqlDictionaryStore(db), admin, area.id, 10 ** 9, nd.OverrideIn(text="Х"))
        nd.set_override(SqlDictionaryStore(db), admin, area.id, item.id, nd.OverrideIn(text="Своя формулировка"))
        assert db.scalar(select(ChecklistOverride).where(
            ChecklistOverride.area_id == area.id)) is not None
        # пустая формулировка без отключения и службы — «как в шаблоне»: запись удаляется
        nd.set_override(SqlDictionaryStore(db), admin, area.id, item.id, nd.OverrideIn(text="  "))
        assert db.scalar(select(ChecklistOverride).where(
            ChecklistOverride.area_id == area.id)) is None
        # очистка несуществующей особенности — no-op
        nd.set_override(SqlDictionaryStore(db), admin, area.id, item.id, nd.OverrideIn(text=""))
        assert nd.reset_override(SqlDictionaryStore(db), admin, area.id, item.id) == 0
    finally:
        _drop(db, item, area, zone)


# ── службы ───────────────────────────────────────────────────────────────────

def _service(db, **kw) -> ResponsibilityService:
    svc = ResponsibilityService(name=_name("Служба"), use_telegram=True, **kw)
    db.add(svc)
    db.commit()
    return svc


def _service_in(svc: ResponsibilityService, **kw) -> nd.ServiceIn:
    return nd.ServiceIn(**{"name": svc.name, "use_telegram": True, **kw})


def test_service_validation_and_not_found(db, admin):
    with pytest.raises(Rejected, match="Введите название службы"):
        nd.create_service(SqlDictionaryStore(db), admin, nd.ServiceIn(name=" ", use_telegram=True))
    with pytest.raises(NotFound, match="Служба не найдена"):
        nd.update_service(SqlDictionaryStore(db), admin, 10 ** 9, nd.ServiceIn(name="Х", use_telegram=True))
    with pytest.raises(NotFound, match="Служба не найдена"):
        nd.delete_service(SqlDictionaryStore(db), admin, 10 ** 9)


def test_update_service_renames_open_items(db, admin, freeze):
    svc = _service(db)
    zone = _zone(db)
    area = _area(db, zone)
    item = ZoneChecklistItem(zone_id=zone.id, text="Пункт службы", sort_order=1, service_id=svc.id)
    db.add(item)
    db.commit()
    with _smena(db, freeze):
        new_name = _name("Служба новая")
        out = nd.update_service(SqlDictionaryStore(db), admin, svc.id, _service_in(svc, name=new_name))
        assert out["open_items_updated"] >= 1
        db.expire_all()
        names = set(db.scalars(select(NightCheckItem.service_name)
                               .where(NightCheckItem.service_id == svc.id)))
        assert names == {new_name}
    _drop(db, item, area, zone, svc)
