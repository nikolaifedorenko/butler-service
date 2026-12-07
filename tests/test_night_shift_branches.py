"""Ветви хода ночной смены (night/application/shift.py): гоночные «не найдено» области
и пункта между запросами, отсутствующий шаг обхода каров, пояснения текущей смены
до/после 20:00, запрет переоткрытия чужой закрытой области, «Кар не найден» и
отключённый кар, подтверждение завершения обхода каров, сбой шага каров, повторное
завершение шага, состав причин неполного закрытия смены."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import errors
from app.core.auth import Principal
from app.core.identity import User
from app.modules.cars.adapters.orm import Car
from app.modules.cars.application.cars import CarOpError
from app.modules.night.application import shift
from app.modules.night.application.catalog import NightAreaSection
from app.modules.people.application import Employee


def _principal(db: Session, username: str) -> Principal:
    user = db.scalar(select(User).where(User.username == username))
    assert user is not None, username
    return Principal(user, db.get(Employee, user.employee_id) if user.employee_id else None)


BAD_ID = 10**9 + 7


# ── гоночные «не найдено» ────────────────────────────────────────────────────

def test_open_section_race_section_vanishes(db, open_shift, monkeypatch):
    """Область удалили между поиском отчёта и загрузкой области — честный NotFound."""
    with open_shift() as rep:
        sec = next(s for s in rep.areas if s.area_id is not None)
        real_get = Session.get

        def flaky(self, entity, ident, **kw):
            if entity is NightAreaSection:
                return None
            return real_get(self, entity, ident, **kw)

        monkeypatch.setattr(Session, "get", flaky)
        with pytest.raises(errors.NotFound, match="Область не найдена"):
            shift._open_section(db, sec.id)


def test_item_marks_race_item_vanishes(db, open_shift, monkeypatch):
    """Пункт исчез между поиском области и её загрузкой — честный NotFound."""
    with open_shift() as rep:
        sec = next(s for s in rep.areas if s.area_id is not None and s.items)
        item = sec.items[0]
        real_get = Session.get

        def flaky(self, entity, ident, **kw):
            obj = real_get(self, entity, ident, **kw)
            if entity is NightAreaSection and obj is not None:
                obj.items = []
            return obj

        monkeypatch.setattr(Session, "get", flaky)
        with pytest.raises(errors.NotFound, match="Пункт не найден"):
            shift._item_for_marks(db, item.id)


def test_cars_section_missing(db):
    with pytest.raises(errors.NotFound, match="Проверка электрокаров"):
        shift._cars_section(db, BAD_ID)


# ── пояснения текущей смены ──────────────────────────────────────────────────

@pytest.mark.parametrize("utc_iso, fragment", [
    ("2029-01-15 09:00:00", "ещё не началась"),                # 12:00 объекта — до 20:00
    ("2029-01-15 20:00:00", "началась — отчёт создаётся"),     # 23:00 объекта — после 20:00
])
def test_current_report_unavailable_notes(db, freeze, utc_iso, fragment):
    with freeze(utc_iso):
        out = shift.current_report(db)
    assert out["available"] is False and fragment in out["note"]


# ── объекты обхода ───────────────────────────────────────────────────────────

def test_take_closed_section_by_other_forbidden(db, open_shift):
    """Закрытую область переоткрывает закрывший или супервайзер — сотруднику отказ."""
    with open_shift() as rep:
        boss, other = _principal(db, "admin"), _principal(db, "ivanov")
        sec = next(s for s in rep.areas if s.area_id is not None)
        shift.close_section(db, boss, sec.id, force_unanswered=True)
        with pytest.raises(errors.Conflict, match="переоткрыть может"):
            shift.take_section(db, other, sec.id)


# ── обход электрокаров ───────────────────────────────────────────────────────

def _check_kwargs(**kw):
    base = dict(found=True, found_location="", moved=False, location="", canopy=True,
                charge="", on_charge=False, condition="ok", trash=False, clean=True,
                comment="", photo_refs=[])
    base.update(kw)
    return base


def test_check_car_unknown(db, open_shift):
    with open_shift() as rep, pytest.raises(errors.NotFound, match="Кар не найден"):
        shift.check_car(db, _principal(db, "admin"), rep.id, BAD_ID, **_check_kwargs())


def test_check_car_inactive_conflict(db, open_shift):
    car = Car(number="T" + uuid.uuid4().hex[:8], active=False)
    db.add(car)
    db.commit()
    try:
        with open_shift() as rep, pytest.raises(errors.Conflict, match="Кар отключён"):
            shift.check_car(db, _principal(db, "admin"), rep.id, car.id, **_check_kwargs())
    finally:
        db.delete(car)
        db.commit()


def test_finish_cars_requires_confirmation(db, open_shift):
    with open_shift() as rep, pytest.raises(errors.ConfirmationRequired, match="Не проверено каров"):
        shift.finish_cars(db, _principal(db, "admin"), rep.id)


def test_finish_cars_wraps_car_step_error(db, open_shift, monkeypatch):
    def boom(*a, **k):
        raise CarOpError("Смена закрыта — правки недоступны")

    monkeypatch.setattr(shift, "finish_cars_step", boom)
    with open_shift() as rep, pytest.raises(errors.Conflict, match="правки недоступны"):
        shift.finish_cars(db, _principal(db, "admin"), rep.id, ack=True)


def test_finish_cars_twice_keeps_section_done(db, open_shift):
    with open_shift() as rep:
        me = _principal(db, "admin")
        assert shift.finish_cars(db, me, rep.id, ack=True)["cars_step_done"] is True
        again = shift.finish_cars(db, me, rep.id, ack=True)
        assert again["cars_step_done"] is True


# ── закрытие смены ───────────────────────────────────────────────────────────

def test_close_report_reasons_only_cars_step(db, open_shift):
    """Все области закрыты, обход каров не завершён — причина одна, про области ни слова."""
    with open_shift() as rep:
        me = _principal(db, "admin")
        for sec in rep.areas:
            shift.close_section(db, me, sec.id, force_unanswered=True)
        with pytest.raises(errors.ConfirmationRequired) as exc:
            shift.close_report(db, me, rep.id)
    message = str(exc.value)
    assert "незакрытых областей" not in message
    assert "Проверка электрокаров» не завершён" in message


def test_close_report_reasons_only_open_areas(db, open_shift):
    """Обход каров завершён, области открыты — причина одна, про каров ни слова."""
    with open_shift() as rep:
        me = _principal(db, "admin")
        rep.cars_step_done = True
        db.flush()
        with pytest.raises(errors.ConfirmationRequired) as exc:
            shift.close_report(db, me, rep.id)
    message = str(exc.value)
    assert "незакрытых областей" in message
    assert "электрокаров" not in message
