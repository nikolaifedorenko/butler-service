"""Правки справочника сохраняют вложения в отчётах ночной смены."""
import datetime as dt
from typing import NamedTuple

import pytest
from sqlalchemy import delete

from app.core import media
from app.modules.night.adapters.dictionaries import SqlDictionaryStore
from app.modules.night.application import dictionaries, shift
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
from tests.test_night_shift_operations import _principal
from tests.test_night_write_concurrency import _race

PNG = b"\x89PNG\r\n\x1a\n"


class Checklist(NamedTuple):
    report: int
    area: int
    section: int
    source_kind: str
    sources: list[int]
    checks: list[int]


@pytest.fixture()
def checklist(db, request, tmp_path, monkeypatch):
    monkeypatch.setattr(media, "BASE_DIR", tmp_path)
    monkeypatch.setattr(media, "UPLOAD_ROOT", tmp_path / "data" / "uploads")
    zone = NightZone(name="Зона проверки вложений")
    area = NightArea(name="Объект проверки вложений", zone=zone)
    db.add(area)
    db.flush()
    source_kind = request.param
    if source_kind == "zone":
        sources = [ZoneChecklistItem(zone_id=zone.id, text=text) for text in ("С вложением", "Без вложения")]
    else:
        sources = [ChecklistItem(area_id=area.id, text=text) for text in ("С вложением", "Без вложения")]
    db.add_all(sources)
    db.flush()
    checks = [NightCheckItem(text=source.text, sort_order=order,
                             item_id=source.id if source_kind == "area" else None,
                             zone_item_id=source.id if source_kind == "zone" else None)
              for order, source in enumerate(sources)]
    snapshot = [{"id": source.id, "src": source_kind, "text": source.text} for source in sources]
    if source_kind == "area":
        snapshot[1].pop("src")  # Снимок собственного пункта до введения шаблонов зон.
    section = NightAreaSection(area_id=area.id, zone_id=zone.id, name=area.name, items=checks, snapshot=snapshot)
    report = NightReport(date=dt.date(2000, 1, 7), areas=[section])
    db.add(report)
    db.commit()
    data = Checklist(report.id, area.id, section.id, source_kind, [src.id for src in sources],
                     [row.id for row in checks])
    try:
        yield data
    finally:
        db.rollback()
        db.expire_all()
        db.execute(delete(media.Photo).where(media.Photo.kind == "night_item",
                                              media.Photo.ref_id.in_(data.checks)))
        db.delete(db.get(NightReport, data.report))
        db.flush()
        db.execute(delete(ChecklistOverride).where(ChecklistOverride.area_id == area.id))
        for source in sources:
            db.delete(source)
        db.flush()
        db.delete(area)
        db.flush()
        db.delete(zone)
        db.commit()


def _read_section(client, data):
    response = client.get(f"/api/night/reports/{data.report}")
    assert response.is_success, response.text
    report = response.json()["report"]
    return report, next(row for row in report["areas"] if row["id"] == data.section)


def _upload(client, check_id):
    response = client.post(f"/api/night/items/{check_id}/photo", files={"file": ("proof.png", PNG, "image/png")})
    assert response.is_success, response.text
    return response.json()["photo"]


@pytest.mark.parametrize("checklist", ["area", "zone"], indirect=True)
@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_disabled_dictionary_item_preserves_unanswered_check_with_photo(manager_client, db, checklist, method):
    photo = _upload(manager_client, checklist.checks[0])
    _, before = _read_section(manager_client, checklist)
    assert before["status"] == "free"
    assert all(item["answer"] == "" for item in before["items"])
    prefix = "zone-items" if checklist.source_kind == "zone" else "items"
    for source_id, item in zip(checklist.sources, before["items"], strict=True):
        response = manager_client.request(method, f"/api/night/{prefix}/{source_id}",
                                          json={"active": False, "text": item["text"]} if method == "PUT" else None)
        assert response.is_success, response.text

    _, live = _read_section(manager_client, checklist)
    assert [(item["id"], item["answer"]) for item in live["items"]] == [(checklist.checks[0], "")]
    assert [saved["id"] for saved in live["items"][0]["photos"]] == [photo["id"]]
    section = db.get(NightAreaSection, checklist.section, populate_existing=True)
    assert [entry["id"] for entry in section.snapshot] == [checklist.sources[0]]
    response = manager_client.post(f"/api/night/reports/{checklist.report}/close", json={"force_unanswered": True})
    assert response.is_success, response.text
    closed, archive = _read_section(manager_client, checklist)
    assert closed["status"] == "closed"
    assert [saved["id"] for saved in archive["items"][0]["photos"]] == [photo["id"]]
    assert manager_client.get(photo["url"]).content == PNG


@pytest.mark.parametrize("checklist", ["zone"], indirect=True)
def test_dictionary_override_does_not_replace_section_with_photo(manager_client, checklist):
    photo = _upload(manager_client, checklist.checks[0])
    response = manager_client.put(f"/api/night/areas/{checklist.area}/overrides/{checklist.sources[0]}",
                                  json={"disabled": True})
    assert response.is_success, response.text
    _, refreshed = _read_section(manager_client, checklist)
    check = next((item for item in refreshed["items"] if item["id"] == checklist.checks[0]), None)
    assert check is not None
    assert [saved["id"] for saved in check["photos"]] == [photo["id"]]


@pytest.mark.parametrize("checklist", ["area"], indirect=True)
def test_deactivation_waits_for_concurrent_photo_upload(app_stack, manager_client, checklist, tmp_path):
    path = tmp_path / "proof.png"
    path.write_bytes(PNG)
    ref = media.UploadRef(filename=path.name, tmp_path=path, size=len(PNG), head=PNG)
    photo, deactivation = _race(
        app_stack["SessionLocal"],
        lambda db: shift.add_item_photo(db, _principal(db, "volkov"), checklist.checks[0], ref),
        lambda db: dictionaries.delete_item(SqlDictionaryStore(db), _principal(db, "admin"), checklist.sources[0]),
    )
    assert deactivation.result() == 0
    _, refreshed = _read_section(manager_client, checklist)
    check = next(item for item in refreshed["items"] if item["id"] == checklist.checks[0])
    assert [saved["id"] for saved in check["photos"]] == [photo["id"]]
