"""Параллельные операции ночной смены через независимые транзакции PostgreSQL."""

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic, sleep

import pytest
from sqlalchemy import delete, select, text

from app.core import errors, media
from app.core.db import transaction
from app.modules.cars.adapters.orm import Car, CarHistory, CarNightCheck
from app.modules.night.application import night, shift
from app.modules.night.models import NightAreaSection, NightCheckItem, NightInterception, NightReport
from tests.test_night_shift_operations import _principal

REPORT_DATE = dt.date(2000, 1, 1)


@pytest.fixture()
def shift_rows(db):
    report = NightReport(date=REPORT_DATE, areas=[
        NightAreaSection(name="Тестовая область", items=[NightCheckItem(text="Пункт")]),
        NightAreaSection(name="Электрокары", category="cars"),
    ])
    car = Car(number="night-write-concurrency")
    db.add_all([report, car])
    db.commit()
    report_id, section_id, item_id, car_id = report.id, report.areas[0].id, report.areas[0].items[0].id, car.id
    try:
        yield report_id, section_id, item_id, car_id
    finally:
        db.rollback()
        db.execute(delete(media.Photo).where(media.Photo.kind == "night_item", media.Photo.ref_id == item_id))
        db.execute(delete(media.Photo).where(media.Photo.kind == "car_check", media.Photo.ref_id.in_(
            select(CarNightCheck.id).where(CarNightCheck.report_id == report_id))))
        db.execute(delete(CarNightCheck).where(CarNightCheck.report_id == report_id))
        db.execute(delete(CarHistory).where(CarHistory.car_id == car_id))
        db.execute(delete(NightInterception).where(NightInterception.report_id == report_id))
        db.delete(db.get(NightReport, report_id))
        db.delete(db.get(Car, car_id))
        db.commit()


def _race(SessionLocal, first_action, second_action):
    """Не фиксируем первое изменение, пока второй запрос не упрётся в замок или не завершится."""
    started = Queue()

    def second():
        with SessionLocal() as db:
            db.execute(text("SET LOCAL statement_timeout = '10s'"))
            started.put(db.scalar(text("SELECT pg_backend_pid()")))
            return second_action(db)

    with ThreadPoolExecutor(max_workers=1) as pool, SessionLocal() as first, SessionLocal() as observer:
        with transaction(first):
            first_result = first_action(first)
            first.flush()
            pending = pool.submit(second)
            pid = started.get(timeout=5)
            deadline = monotonic() + 5
            while not pending.done() and not observer.scalar(text("SELECT pg_blocking_pids(:pid)"), {"pid": pid}):
                assert monotonic() < deadline, "Второй запрос не дошёл до записи"
                sleep(0.01)
        return first_result, pending


def _check(db, report_id, car_id, comment):
    return shift.check_car(db, _principal(db, "volkov"), report_id, car_id,
                           found=True, found_location="", moved=False, location="", canopy=True,
                           charge="half", on_charge=False, condition="ok", trash=False, clean=True,
                           comment=comment, photo_refs=[])


def test_concurrent_first_car_checks_update_one_row(app_stack, db, shift_rows):
    report_id, _, _, car_id = shift_rows
    first, second = _race(app_stack["SessionLocal"],
                          lambda db: _check(db, report_id, car_id, "первая"),
                          lambda db: _check(db, report_id, car_id, "вторая"))
    assert first["id"] == second.result()["id"]
    checks = db.scalars(select(CarNightCheck).where(CarNightCheck.report_id == report_id)).all()
    assert [(c.id, c.comment) for c in checks] == [(first["id"], "вторая")]


def test_concurrent_take_requires_confirmed_interception(app_stack, db, shift_rows):
    _, section_id, _, _ = shift_rows
    first_user, second_user = _principal(db, "volkov"), _principal(db, "ivanov")
    _, second = _race(app_stack["SessionLocal"],
                      lambda db: shift.take_section(db, _principal(db, "volkov"), section_id),
                      lambda db: shift.take_section(db, _principal(db, "ivanov"), section_id))
    with pytest.raises(errors.ConfirmationRequired) as exc:
        second.result()
    assert exc.value.detail["interception"] is True
    assert db.get(NightAreaSection, section_id, populate_existing=True).taken_by == first_user.user.id
    shift.take_section(db, second_user, section_id, ack=True)
    history = db.scalars(select(NightInterception).where(NightInterception.section_id == section_id)).all()
    assert [(entry.from_user_id, entry.to_user_id) for entry in history] == [
        (first_user.user.id, second_user.user.id),
    ]


@pytest.mark.parametrize("close_target", ["section", "report"])
@pytest.mark.parametrize("edit", ["answer", "photo"])
def test_close_rejects_concurrent_mark_or_photo(app_stack, db, shift_rows, close_target, edit, tmp_path, monkeypatch):
    report_id, section_id, item_id, _ = shift_rows
    monkeypatch.setattr(media, "BASE_DIR", tmp_path)
    png = b"\x89PNG\r\n\x1a\n"
    upload = tmp_path / "source.png"
    upload.write_bytes(png)
    ref = media.UploadRef(filename=upload.name, tmp_path=upload, size=len(png), head=png)

    def close(db):
        principal = _principal(db, "admin")
        if close_target == "section":
            return shift.close_section(db, principal, section_id, force_unanswered=True)
        return shift.close_report(db, principal, report_id, force=True)

    def edit_item(db):
        principal = _principal(db, "volkov")
        if edit == "answer":
            return shift.answer_item(db, principal, item_id, "ok")
        return shift.add_item_photo(db, principal, item_id, ref)

    _, second = _race(app_stack["SessionLocal"], close, edit_item)
    with pytest.raises(errors.Conflict):
        second.result()
    assert db.get(NightCheckItem, item_id, populate_existing=True).answer == ""
    assert db.scalar(select(media.Photo.id).where(media.Photo.kind == "night_item", media.Photo.ref_id == item_id)) is None


def test_auto_close_cannot_overwrite_concurrent_manual_close(app_stack, db, shift_rows):
    report_id, _, _, _ = shift_rows
    _, auto = _race(app_stack["SessionLocal"],
                    lambda db: shift.close_report(db, _principal(db, "admin"), report_id, force=True),
                    lambda db: night.sync_reports(db, force=True))
    assert REPORT_DATE.isoformat() not in auto.result()["closed"]
    assert db.get(NightReport, report_id, populate_existing=True).close_reason == "manual"


def test_car_check_uses_latest_legacy_record_and_keeps_history(db, shift_rows):
    report_id, _, _, car_id = shift_rows
    latest = CarNightCheck(report_id=report_id, car_id=car_id, comment="последняя",
                           checked_at=dt.datetime(2000, 1, 2, 0, 10, tzinfo=dt.UTC))
    oldest = CarNightCheck(report_id=report_id, car_id=car_id, comment="предыдущая",
                           checked_at=dt.datetime(2000, 1, 2, 0, 5, tzinfo=dt.UTC))
    db.add_all([latest, oldest])
    db.flush()
    latest_photo = media.Photo(kind="car_check", ref_id=latest.id, filename="latest.png")
    oldest_photo = media.Photo(kind="car_check", ref_id=oldest.id, filename="oldest.png")
    db.add_all([latest_photo, oldest_photo])
    db.commit()

    before = next(e for e in shift.cars_state(db, report_id)["list"] if e["car"]["id"] == car_id)
    assert before["check"]["id"] == latest.id
    assert [p["id"] for p in before["check"]["photos"]] == [latest_photo.id]
    saved = _check(db, report_id, car_id, "уточнённая")
    assert saved["id"] == latest.id
    archive = shift.report(db, report_id)["car_checks"]
    assert [(c["id"], c["comment"], [p["id"] for p in c["photos"]]) for c in archive] == [
        (oldest.id, "предыдущая", [oldest_photo.id]), (latest.id, "уточнённая", [latest_photo.id]),
    ]


@pytest.mark.parametrize("close_target", ["section", "report"])
def test_close_rejects_concurrent_photo_deletion(app_stack, db, shift_rows, close_target):
    report_id, section_id, item_id, _ = shift_rows
    owner = _principal(db, "volkov")
    photo = media.Photo(kind="night_item", ref_id=item_id, filename="test.png", uploaded_by=owner.user.id)
    db.add(photo)
    db.commit()

    def close(db):
        principal = _principal(db, "admin")
        if close_target == "section":
            return shift.close_section(db, principal, section_id, force_unanswered=True)
        return shift.close_report(db, principal, report_id, force=True)

    _, second = _race(app_stack["SessionLocal"], close,
                      lambda db: media.delete_photo(db, _principal(db, "volkov"), photo.id))
    with pytest.raises(errors.Forbidden):
        second.result()
    assert db.scalar(select(media.Photo.id).where(media.Photo.id == photo.id)) == photo.id


def test_parallel_first_sync(night_sessions, monkeypatch):
    from app.core.settings_store import Setting

    local = dt.datetime(2027, 1, 1, 7, 59, tzinfo=night.TZ)
    monkeypatch.setattr(night, "local_now", lambda: local)

    def sync(db):
        return night.sync_reports(db, force=True)["created"]

    def sync_at_deadline(db):
        # Второй старт уже после границы смены. Он должен прочитать дату
        # первого запуска, даже если тот ещё не зафиксировал транзакцию.
        nonlocal local
        local = local.replace(hour=8, minute=0)
        return sync(db)

    first, second = _race(night_sessions, sync, sync_at_deadline)
    assert first + second.result() == ["2026-12-31"]
    with night_sessions() as db:
        assert db.get(Setting, "night_start_date").value == "2026-12-31"
        assert db.scalars(select(NightReport.date)).all() == [dt.date(2026, 12, 31)]
