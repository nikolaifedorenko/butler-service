"""Ветви ночного модуля (night/application/night.py): отчёт будущей смены до 20:00 не
создаётся, повторная синхронизация в пределах интервала пропускается, защита удаления
фото: чужой тип фото — можно, закрытая область — переоткрыть, закрытый отчёт (пункт
или обход каров) — переоткрыть отчёт."""
from __future__ import annotations

import datetime as dt
import time
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.cars.adapters.orm import Car, CarNightCheck
from app.modules.night.application import night
from app.modules.night.models import NightAreaSection, NightReport


def test_ensure_report_skips_future_shift_before_start(db, freeze):
    """Отчёт за ещё не начавшуюся смену не создаётся раньше 20:00."""
    future = dt.date.today() + dt.timedelta(days=2)
    with freeze(f"{future.isoformat()} 09:00:00"):        # 12:00 объекта — до старта
        assert night.ensure_report(db, future) is None


def test_sync_reports_before_start_skips_todays_shift(db, freeze, monkeypatch):
    monkeypatch.setattr(night, "_last_sync", {"ts": 0.0})
    monkeypatch.setattr(night, "BACKFILL_DAYS", 1)
    # Внутренняя фиксация sync_reports не должна менять отчёты других тестов.
    with (
        Session(bind=db.connection(), join_transaction_mode="create_savepoint") as session,
        freeze("2093-04-06 15:00:00"),  # 18:00 объекта
    ):
        night.report_store(session).save_start_date(dt.date(2093, 4, 5))
        result = night.sync_reports(session, force=True)
        assert result["created"] == ["2093-04-05"]
        assert session.scalar(select(NightReport.id).where(
            NightReport.date == dt.date(2093, 4, 6))) is None


def test_sync_reports_throttled_within_interval(db):
    """Повторный вызов чаще SYNC_INTERVAL_SECONDS пропускается без работы с базой."""
    night._last_sync["ts"] = time.monotonic()
    try:
        assert night.sync_reports(db) == {"created": [], "closed": [], "skipped": True}
    finally:
        night._last_sync["ts"] = 0.0


def test_photo_blocker_ignores_foreign_kind(db):
    assert night.photo_delete_blocker(db, SimpleNamespace(kind="avatar", ref_id=1)) is None


def _area_section(rep) -> NightAreaSection:
    return next(s for s in rep.areas if s.area_id is not None and s.items)


def test_photo_blocker_done_section(db, open_shift):
    with open_shift() as rep:
        sec = _area_section(rep)
        sec.status = "done"
        db.flush()
        try:
            msg = night.photo_delete_blocker(db, SimpleNamespace(kind="night_item", ref_id=sec.items[0].id))
            assert "закрыта" in msg
        finally:
            sec.status = "free"
            db.flush()


def test_photo_blocker_closed_report(db, open_shift):
    with open_shift() as rep:
        sec = _area_section(rep)
        rep.status = "closed"
        db.flush()
        try:
            msg = night.photo_delete_blocker(db, SimpleNamespace(kind="night_item", ref_id=sec.items[0].id))
            assert "Отчёт" in msg
            car_id = db.scalar(select(Car.id).limit(1))
            check = CarNightCheck(report_id=rep.id, car_id=car_id, car_number="T")
            db.add(check)
            db.flush()
            try:
                msg = night.photo_delete_blocker(db, SimpleNamespace(kind="car_check", ref_id=check.id))
                assert "Отчёт" in msg
            finally:
                db.delete(check)
                db.flush()
        finally:
            rep.status = "open"
            db.flush()
