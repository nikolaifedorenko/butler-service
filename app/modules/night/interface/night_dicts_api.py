"""Справочники ночного обхода: объекты и их пункты, зоны и шаблоны чек-листов, особенности
объектов, ответственные службы. Смотреть — night.view, править — night.edit.
Правила — в ``application/dictionaries.py``."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.core.schemas import ErrorOut, Ok, ValidationErrorOut

from ..application import checks, shift
from ..application import dictionaries as dicts
from ..application.dictionaries import AreaBulkIn, AreaIn, ItemIn, OverrideIn, ServiceIn, ZoneIn
from ..ports.dictionaries import DictionaryStore
from .night_common import router
from .schemas import (
    AreaChecklistOut,
    AreasCreatedOut,
    AreasOut,
    ChangeStartDate,
    CreatedOut,
    ItemAddedOut,
    OverrideSetOut,
    RemovedFromOpenOut,
    SectionsRefreshedOut,
    SectionsRemovedOut,
    ServiceCreatedOut,
    ServiceDeletedOut,
    ServicesOut,
    ServiceUpdatedOut,
    StartDate,
    ZoneDeletedOut,
    ZoneItemAddedOut,
    ZoneItemsOut,
    ZoneOut,
    ZonesOut,
    ZoneUpdatedOut,
)

_dictionary_store: Callable[[Session], DictionaryStore]


def set_dictionary_store(factory: Callable[[Session], DictionaryStore]) -> None:
    global _dictionary_store
    _dictionary_store = factory


def overview_checks(db: Session) -> list[dict]:
    return checks.overview_checks(_dictionary_store(db))


VIEW = require_perm("night.view")
EDIT = require_perm("night.edit")
START_DATE = require_perm("night.start_date")
_START_ERRORS: dict[int | str, dict] = {
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Дата начала доступна только администратору"},
}


@router.get("/start-date", response_model=StartDate, responses=_START_ERRORS)
def get_start_date(principal: Principal = Depends(START_DATE), db: Session = Depends(get_db)) -> StartDate:
    """Дата начала ночных отчётов. Только для администратора."""
    return StartDate(start_date=shift.read_start_date(db, principal))


@router.put("/start-date", response_model=StartDate, responses={
    **_START_ERRORS,
    409: {"model": ErrorOut, "description": "Другой администратор уже изменил дату"},
    422: {"model": ValidationErrorOut, "description": "Требуется календарная дата в формате YYYY-MM-DD"},
})
def put_start_date(payload: ChangeStartDate, principal: Principal = Depends(START_DATE),
                   db: Session = Depends(get_db)) -> StartDate:
    """Изменить дату начала без удаления существующих отчётов. Только для администратора."""
    return StartDate(start_date=shift.change_start_date(db, principal, payload.start_date,
                                                       expected=payload.expected_start_date))


# ─────────────────────────── объекты и свои пункты ───────────────────────────


@router.get("/areas", response_model=AreasOut)
def list_areas(principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    """Объекты обхода с их пунктами."""
    store = _dictionary_store(db)
    return {"areas": dicts.list_areas(store), "can_edit": store.can_edit(principal)}


@router.post("/areas/bulk", response_model=AreasCreatedOut)
def create_areas_bulk(payload: AreaBulkIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Создать однотипные объекты подряд («Вилла », 4001, 12 штук)."""
    return {"created": dicts.create_areas_bulk(_dictionary_store(db), principal, payload)}


@router.post("/areas", response_model=CreatedOut)
def create_area(payload: AreaIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return {"id": dicts.create_area(_dictionary_store(db), principal, payload)}


@router.put("/areas/{area_id}", response_model=SectionsRefreshedOut)
def update_area(area_id: int, payload: AreaIn, principal: Principal = Depends(EDIT),
                db: Session = Depends(get_db)):
    return {"sections_refreshed": dicts.update_area(_dictionary_store(db), principal, area_id, payload)}


@router.delete("/areas/{area_id}", response_model=SectionsRemovedOut)
def delete_area(area_id: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Отключить объект: история закрытых смен остаётся."""
    return {"sections_removed": dicts.delete_area(_dictionary_store(db), principal, area_id)}


@router.post("/areas/{area_id}/items", response_model=ItemAddedOut)
def add_item(area_id: int, payload: ItemIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return dicts.add_item(_dictionary_store(db), principal, area_id, payload)


@router.put("/items/{item_id}", response_model=Ok)
def update_item(item_id: int, payload: ItemIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    dicts.update_item(_dictionary_store(db), principal, item_id, payload)
    return Ok()


@router.delete("/items/{item_id}", response_model=RemovedFromOpenOut)
def delete_item(item_id: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Выключить пункт: в закрытых объектах он остаётся."""
    return {"removed_from_open": dicts.delete_item(_dictionary_store(db), principal, item_id)}


# ─────────────────────────── зоны и шаблон чек-листа ───────────────────────────


@router.get("/zones", response_model=ZonesOut)
def list_zones(principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    """Зоны обхода: сколько в зоне объектов и пунктов шаблона."""
    store = _dictionary_store(db)
    return {"zones": dicts.list_zones(store), "can_edit": store.can_edit(principal)}


@router.post("/zones", response_model=ZoneOut)
def create_zone(payload: ZoneIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return dicts.create_zone(_dictionary_store(db), principal, payload)


@router.put("/zones/{zone_id}", response_model=ZoneUpdatedOut)
def update_zone(zone_id: int, payload: ZoneIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    return {"zone": dicts.update_zone(_dictionary_store(db), principal, zone_id, payload)}


@router.delete("/zones/{zone_id}", response_model=ZoneDeletedOut)
def delete_zone(zone_id: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Отключить зону: объекты и история смен сохраняются."""
    return {"areas_left": dicts.delete_zone(_dictionary_store(db), principal, zone_id)}


@router.get("/zones/{zone_id}/items", response_model=ZoneItemsOut)
def zone_items(zone_id: int, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    """Шаблон чек-листа зоны и её объекты."""
    return dicts.zone_items(_dictionary_store(db), zone_id)


@router.post("/zones/{zone_id}/items", response_model=ZoneItemAddedOut)
def add_zone_item(zone_id: int, payload: ItemIn, principal: Principal = Depends(EDIT),
                  db: Session = Depends(get_db)):
    """Пункт шаблона зоны: попадает в чек-листы всех её объектов."""
    return dicts.add_zone_item(_dictionary_store(db), principal, zone_id, payload)


@router.put("/zone-items/{item_id}", response_model=RemovedFromOpenOut)
def update_zone_item(item_id: int, payload: ItemIn, principal: Principal = Depends(EDIT),
                     db: Session = Depends(get_db)):
    return {"removed_from_open": dicts.update_zone_item(_dictionary_store(db), principal, item_id, payload)}


@router.delete("/zone-items/{item_id}", response_model=RemovedFromOpenOut)
def delete_zone_item(item_id: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Выключить пункт шаблона: в закрытых объектах он остаётся."""
    return {"removed_from_open": dicts.delete_zone_item(_dictionary_store(db), principal, item_id)}


# ─────────────────────────── чек-лист объекта и его особенности ───────────────────────────


@router.get("/areas/{area_id}/checklist", response_model=AreaChecklistOut)
def area_checklist(area_id: int, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    """Чек-лист объекта: шаблон зоны с особенностями, свои пункты и итог."""
    return dicts.area_checklist(_dictionary_store(db), area_id)


@router.put("/areas/{area_id}/overrides/{zone_item_id}", response_model=OverrideSetOut)
def set_override(area_id: int, zone_item_id: int, payload: OverrideIn,
                 principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Особенность объекта для пункта шаблона: своя формулировка, своя служба или отключение."""
    return dicts.set_override(_dictionary_store(db), principal, area_id, zone_item_id, payload)


@router.delete("/areas/{area_id}/overrides/{zone_item_id}", response_model=SectionsRefreshedOut)
def reset_override(area_id: int, zone_item_id: int, principal: Principal = Depends(EDIT),
                   db: Session = Depends(get_db)):
    """Убрать особенность: пункт у объекта снова как в шаблоне зоны."""
    return {"sections_refreshed": dicts.reset_override(_dictionary_store(db), principal, area_id, zone_item_id)}


# ─────────────────────────── ответственные службы ───────────────────────────


@router.get("/services", response_model=ServicesOut)
def list_services(principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    """Службы: каналы, получатели и сколько пунктов за каждой закреплено."""
    store = _dictionary_store(db)
    return {"services": dicts.list_services(store), "can_edit": store.can_edit(principal)}


@router.post("/services", response_model=ServiceCreatedOut)
def create_service(payload: ServiceIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    service = dicts.create_service(_dictionary_store(db), principal, payload)
    return {"id": service["id"], "service": service}


@router.put("/services/{service_id}", response_model=ServiceUpdatedOut)
def update_service(service_id: int, payload: ServiceIn, principal: Principal = Depends(EDIT),
                   db: Session = Depends(get_db)):
    return dicts.update_service(_dictionary_store(db), principal, service_id, payload)


@router.delete("/services/{service_id}", response_model=ServiceDeletedOut)
def delete_service(service_id: int, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Отключить службу: пункты и история закрытых смен остаются."""
    return {"items_total": dicts.delete_service(_dictionary_store(db), principal, service_id)}
