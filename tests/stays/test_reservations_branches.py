"""Ветви заявок брони (application/reservations.py): отказы _check_refs (категория,
переезд, метка, группа, гость, сопровождающие, логистика), создание с посторонним
статусом, бронь «не найдена» в save/set_status, set_main_code без изменений,
закрепление части без start_pos, поздний заезд с битыми датами, пустой список
кандидатов на совместное проживание."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from app.modules.stays.adapters.orm import Assignment, Reservation
from app.modules.stays.application import reservations
from app.modules.stays.application.context import booking_resources
from app.modules.stays.application.reservations import ReservationInvalid

from .helpers import make_category, uniq

BAD_ID = 10**9 + 7
CI = dt.date(2029, 3, 1)
CO = dt.date(2029, 3, 5)


@pytest.fixture(scope="module")
def cat(app_stack):
    """Опубликованная категория фонда на все тесты файла."""
    from tests.conftest import _login

    return make_category(_login(app_stack["app"], "smirnov"), n_units=2)


def _doc(cat, **kw) -> dict:
    doc = {"number": "R" + uniq(), "check_in": CI, "check_out": CO, "category_id": cat["id"],
           "moves": [], "occupants": [], "companions": [], "logistics": [], "fields": {}}
    doc.update(kw)
    return doc


def _res(cat, **kw) -> Reservation:
    cols = {"status": "confirmed", "version": 3, **kw}
    return Reservation(number="B" + uniq(), check_in=CI, check_out=CO,
                       category_id=cat["id"], **cols)


# ── _check_refs: каждый отказ по очереди ─────────────────────────────────────

def test_save_rejects_unknown_category(db, cat):
    with pytest.raises(ReservationInvalid, match="Категория не найдена"):
        reservations.save_reservation(booking_resources(db), _doc(cat, category_id=BAD_ID), None, None)


def test_save_rejects_unknown_move_category(db, cat):
    doc = _doc(cat, moves=[{"move_date": dt.date(2029, 3, 3), "category_id": BAD_ID}])
    with pytest.raises(ReservationInvalid, match="Категория переезда не найдена"):
        reservations.save_reservation(booking_resources(db), doc, None, None)


def test_save_rejects_unknown_label(db, cat):
    with pytest.raises(ReservationInvalid, match="Метка не найдена"):
        reservations.save_reservation(booking_resources(db), _doc(cat, label_id=BAD_ID), None, None)


def test_save_rejects_unknown_group(db, cat):
    with pytest.raises(ReservationInvalid, match="Группа совместного проживания не найдена"):
        reservations.save_reservation(booking_resources(db), _doc(cat, group_id=BAD_ID), None, None)


def test_save_rejects_unknown_guest(db, cat):
    occupants = [{"guest_id": BAD_ID, "role": "main", "date_from": CI, "date_to": CO}]
    with pytest.raises(ReservationInvalid, match="Гость не найден"):
        reservations.save_reservation(booking_resources(db), _doc(cat, occupants=occupants), None, None)


def test_save_rejects_unknown_companion_kind(db, cat):
    companions = [{"kind": "security", "description": "охрана"},
                  {"kind": "wizard", "description": "волшебник"}]
    with pytest.raises(ReservationInvalid, match="Неизвестный тип сопровождающего"):
        reservations.save_reservation(booking_resources(db), _doc(cat, companions=companions), None, None)


def test_save_rejects_unknown_logistics_kind(db, cat):
    logistics = [{"kind": "helicopter", "date": None, "time": "", "description": ""}]
    with pytest.raises(ReservationInvalid, match="Неизвестный тип логистики"):
        reservations.save_reservation(booking_resources(db), _doc(cat, logistics=logistics), None, None)


# ── создание и адресация ─────────────────────────────────────────────────────

def test_new_reservation_rejects_non_initial_status(db, cat):
    with pytest.raises(ReservationInvalid, match="предварительная или подтверждённая"):
        reservations.save_reservation(booking_resources(db), _doc(cat, status="cancelled"), None, None)


def test_save_unknown_reservation(db, cat):
    with pytest.raises(ReservationInvalid, match="Бронь не найдена"):
        reservations.save_reservation(booking_resources(db), _doc(cat), BAD_ID, 0)


def test_set_status_unknown_reservation(db):
    roster = SimpleNamespace(move_dates=lambda rid: [], occupants=lambda rid: {},
                             apply=lambda rid, plan: None)
    with pytest.raises(ReservationInvalid, match="Бронь не найдена"):
        reservations.set_status(booking_resources(db), BAD_ID, "cancelled", 0, roster=roster)


# ── код главного гостя ───────────────────────────────────────────────────────

def test_set_main_code_skips_unchanged(db, cat):
    """Код уже тот же — бронь не трогаем (версия не растёт, список изменений пуст)."""
    r = _res(cat, vip_code_id=None)
    db.add(r)
    db.commit()
    try:
        assert reservations.set_main_code(booking_resources(db), [r], None) == []
        assert r.version == 3
    finally:
        db.delete(r)
        db.commit()


# ── закрепления группы ───────────────────────────────────────────────────────

def test_apply_pins_tolerates_part_without_start_pos(db, cat):
    """Часть без start_pos (резерв под овербукинг OOO) участвует в плане закреплений,
    но не добавляет границу резки сегмента."""
    r = _res(cat)
    db.add(r)
    db.flush()
    part = Assignment(reservation_id=r.id, seg_index=0, unit_id=cat["units"][0]["id"],
                      pinned=True, start_pos=None)
    db.add(part)
    db.commit()
    try:
        reservations._apply_pins(booking_resources(db), [r], [], {"0": None}, {r.id})
        db.refresh(part)
        assert part.pinned is False, "закрепление снято по плану «без объекта»"
        assert r.version == 3, "бронь в versioned — повторный бамп не нужен"
    finally:
        db.delete(part)
        db.delete(r)
        db.commit()


# ── смена статуса ────────────────────────────────────────────────────────────

def test_set_status_late_arrival_rejects_bad_dates(db, cat):
    """no_show → confirmed с датой заезда позже выезда: отказ валидации дат."""
    r = _res(cat, status="no_show")
    db.add(r)
    db.commit()
    roster = SimpleNamespace(move_dates=lambda rid: [], occupants=lambda rid: {},
                             apply=lambda rid, plan: None)
    try:
        with pytest.raises(ReservationInvalid, match="Выезд должен быть позже заезда"):
            reservations.set_status(booking_resources(db), r.id, "confirmed", 3, dt.date(2029, 3, 6), roster=roster)
    finally:
        db.delete(r)
        db.commit()


# ── совместное проживание ────────────────────────────────────────────────────

def test_cohabit_candidates_empty(db, cat):
    r = _res(cat)
    db.add(r)
    db.commit()
    try:
        assert reservations.cohabit_candidates(booking_resources(db), r.id) == []
    finally:
        db.delete(r)
        db.commit()
