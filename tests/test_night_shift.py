"""Ночная смена 20:00–08:00: граница полуночи, создание и автозакрытие отчёта.

Регрессия, которую закрывают эти тесты: ``ensure_report()`` сравнивал время с
«сегодняшней» датой (время объекта раньше ``SHIFT_START``), из-за чего смена,
идущая СЕЙЧАС (например 02:00 ночи), оставалась без отчёта, если сервер стартовал
после 20:00 — раздел «Ночной отчёт» был пуст до самого автозакрытия.
Теперь сравнение идёт с моментом старта смены (20:00 даты смены).

Время фиксируется freezegun'ом: в тестах оно указывается в UTC, APP_TZ=Europe/Moscow (+3).
"""
from __future__ import annotations

import datetime as dt

from app.core.settings_store import Setting
from app.core.time import TZ, local_now
from app.modules.night.application.night import (
    SHIFT_END,
    SHIFT_START,
    close_deadline,
    current_shift_date,
    ensure_report,
    finalize_report,
    sync_reports,
)

# смена, на которой проверяем: заведомо вне окна автобэкапа sync_reports (31 день),
# чтобы тесты не пересекались с демо-данными текущего месяца
SHIFT_DATE = dt.date(2026, 5, 10)
UTC_DURING_SHIFT = "2026-05-10 23:00:00"    # 02:00 МСК 11.05 — смена 10.05 идёт
UTC_BEFORE_SHIFT = "2026-05-10 15:00:00"    # 18:00 МСК 10.05 — смена ещё не началась
UTC_AFTER_DEADLINE = "2026-05-11 06:00:00"  # 09:00 МСК 11.05 — дедлайн 08:00 прошёл


def _cleanup(db, dates: set[dt.date]) -> None:
    """Удалить отчёты, созданные тестом (каскад убирает области и пункты)."""
    from sqlalchemy import select

    from app.modules.night.models import NightReport

    for rep in db.scalars(select(NightReport).where(NightReport.date.in_(dates))):
        db.delete(rep)
    db.commit()


def test_shift_boundaries_are_consistent():
    """12:00 ночи принадлежит смене, начавшейся накануне в 20:00."""
    assert dt.time(20, 0) == SHIFT_START
    assert dt.time(8, 0) == SHIFT_END
    assert close_deadline(SHIFT_DATE) == dt.datetime(2026, 5, 11, 8, 0, tzinfo=TZ)


def test_during_shift_now_is_after_shift_start(freeze):
    with freeze(UTC_DURING_SHIFT):
        now = local_now()
        assert now.date() == SHIFT_DATE + dt.timedelta(days=1)
        assert current_shift_date() == SHIFT_DATE
        # ключевая проверка: «сейчас» уже позже старта смены 10.05 в 20:00
        assert now >= dt.datetime.combine(SHIFT_DATE, SHIFT_START, TZ)


def test_ensure_report_creates_otchet_dlya_idushchei_smeny(freeze, db):
    """Регрессия: в 02:00 идущая смена обязана получить отчёт."""
    created: set[dt.date] = set()
    try:
        with freeze(UTC_DURING_SHIFT):
            rep = ensure_report(db, SHIFT_DATE)
            assert rep is not None, (
                "отчёт для ИДУЩЕЙ ночной смены не создан — раздел «Ночной отчёт» "
                "будет пуст до автозакрытия (старая ошибка сравнения с today)")
            assert rep.date == SHIFT_DATE
            assert rep.status == "open"
            created.add(SHIFT_DATE)
            # снимок областей непустой: обход можно вести сразу
            assert len(rep.areas) >= 1
            assert any(s.category == "cars" for s in rep.areas), \
                "шаг «Проверка электрокаров» не создан"
    finally:
        _cleanup(db, created)


def test_ensure_report_ne_sozdaet_budushchuyu_smenu(freeze, db):
    """До 20:00 отчёт будущей смены не создаётся (батлеры не видят «завтрашний» обход)."""
    created: set[dt.date] = set()
    try:
        with freeze(UTC_BEFORE_SHIFT):
            assert local_now() < dt.datetime.combine(SHIFT_DATE, SHIFT_START, TZ)
            rep = ensure_report(db, SHIFT_DATE)
            assert rep is None, "отчёт создан раньше начала смены"
    finally:
        _cleanup(db, created)


def test_sync_reports_zakryvaet_nastupivshii_dedlain(freeze, db, restore_start_date):
    """После 08:00 отчёт закрывается сам; незакрытые области дают итог «неполный»."""
    from sqlalchemy import select

    from app.modules.night.models import NightReport

    created: set[dt.date] = set()
    try:
        with freeze(UTC_DURING_SHIFT):
            rep = ensure_report(db, SHIFT_DATE)
            assert rep is not None
            created.add(SHIFT_DATE)
            rep_id = rep.id

        with freeze(UTC_AFTER_DEADLINE):
            db.merge(Setting(key="night_start_date", value="2027-01-01"))
            db.commit()
            before = {d for (d,) in db.execute(select(NightReport.date))}
            sync_reports(db, force=True)   # force: в тестах троттлинг не нужен
            after = {d for (d,) in db.execute(select(NightReport.date))}
            created.update(after - before)
            assert after == before

            rep = db.get(NightReport, rep_id)
            assert rep.status == "closed", "отчёт не закрыт после дедлайна 08:00"
            assert rep.result == "partial", \
                f"ожидался итог «неполный» (области не закрыты), получено {rep.result!r}"
            assert rep.closed_at is not None
    finally:
        _cleanup(db, created)


def test_finalize_report_polnyi_itog_pri_zakrytyh_oblastyah(freeze, db):
    """Все области закрыты + шаг электрокаров завершён → итог «полный»."""
    created: set[dt.date] = set()
    try:
        with freeze(UTC_DURING_SHIFT):
            rep = ensure_report(db, SHIFT_DATE)
            assert rep is not None
            created.add(SHIFT_DATE)
            for sec in rep.areas:
                sec.status = "done"
                sec.closed_at = local_now()
            rep.cars_step_done = True
            db.commit()
            result = finalize_report(rep)
            db.commit()
            assert result == "full", f"ожидался «полный», получено {result!r}"
    finally:
        _cleanup(db, created)


def test_today_report_dostupen_vo_vremya_smeny(freeze, manager_client, db, restore_start_date):
    """GET /api/night/today во время идущей смены отдаёт отчёт, а не «ещё не началась»."""
    from sqlalchemy import select

    from app.modules.night.models import NightReport

    def dates() -> set[dt.date]:
        return {d for (d,) in db.execute(select(NightReport.date))}

    before = dates()
    try:
        with freeze(UTC_DURING_SHIFT):
            today_shift = current_shift_date()
            db.merge(Setting(key="night_start_date", value=today_shift.isoformat()))
            db.commit()
            sync_reports(db, force=True)
            r = manager_client.get("/api/night/today")
            assert r.status_code == 200, r.text
            data = r.json()
            assert data["available"] is True, (
                f"во время идущей смены отчёт недоступен: {data.get('note')!r}")
            assert data["report"]["date"] == today_shift.isoformat()
            assert data["report"]["status"] == "open"
    finally:
        db.expire_all()
        _cleanup(db, dates() - before)


def test_initial_start_date():
    from app.modules.night.domain import shift

    day = dt.date(2027, 1, 1)
    earliest = dt.date(2025, 11, 20)
    for hour, minute, expected in (
        (7, 59, dt.date(2026, 12, 31)),
        (8, 0, day),
        (11, 59, day),
        (19, 59, day),
        (20, 0, day),
    ):
        local = dt.datetime(2027, 1, 1, hour, minute, tzinfo=TZ)
        assert shift.initial_start_date(local, None) == expected
        assert shift.initial_start_date(local, earliest) == earliest


def test_first_sync_and_restart(night_sessions, freeze):
    for utc in ("05:00", "08:59", "16:59"):
        with night_sessions() as db, freeze(f"2027-01-01 {utc}:00"):
            assert sync_reports(db, force=True)["created"] == []
            assert db.get(Setting, "night_start_date").value == "2027-01-01"
    with night_sessions() as db, freeze("2027-01-01 17:00:00"):
        assert sync_reports(db, force=True)["created"] == ["2027-01-01"]
    with night_sessions() as db, freeze("2027-01-04 05:00:00"):
        result = sync_reports(db, force=True)
        assert result["created"] == ["2027-01-02", "2027-01-03"]
        assert set(result["closed"]) == {"2027-01-01", "2027-01-02", "2027-01-03"}


def test_existing_history_and_backfill_limit(night_sessions, freeze):
    from app.modules.night.models import NightReport

    with night_sessions() as db, freeze("2027-02-01 17:00:00"):
        db.add_all([NightReport(date=dt.date(2027, 1, 2)), NightReport(date=dt.date(2026, 12, 1))])
        db.commit()
        result = sync_reports(db, force=True)
        assert db.get(Setting, "night_start_date").value == "2026-12-01"
        assert result["created"] == ["2027-01-01", *[f"2027-01-{d:02}" for d in range(3, 32)], "2027-02-01"]
        assert "2026-12-01" in result["closed"]
