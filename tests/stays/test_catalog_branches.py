"""Ветви справочников брони (stays/application/stays_catalog.py): конфликт названия
метки, «не найдено» и «используется в бронях» при удалении метки, сотрудник не найден
в списке сопровождения, настройки пересоздают недостающую строку, лимит и коэффициент
вне допустимого диапазона."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.modules.fund.application.catalog import CategoryState
from app.modules.fund.application.fund import FundConflict, FundError
from app.modules.stays.adapters.dictionaries import SqlStayCatalog
from app.modules.stays.adapters.orm import Label, Reservation, StaysSettings
from app.modules.stays.application import stays_catalog

BAD_ID = 10**9 + 7


def test_save_label_conflict(db):
    title = "Метка " + uuid.uuid4().hex[:6]
    lb = Label(title=title, color="#112233")
    db.add(lb)
    db.commit()
    try:
        with pytest.raises(FundConflict, match="уже есть"):
            stays_catalog.save_label(SqlStayCatalog(db), {"title": title, "color": "#445566"}, None)
    finally:
        db.delete(lb)
        db.commit()


def test_delete_label_missing(db):
    with pytest.raises(FundError, match="Метка не найдена"):
        stays_catalog.delete_label(SqlStayCatalog(db), BAD_ID)


def test_delete_label_in_use(db):
    cat = db.scalar(select(CategoryState.category_id))
    lb = Label(title="Метка " + uuid.uuid4().hex[:6], color="#112233")
    db.add(lb)
    db.flush()
    r = Reservation(number="LBL" + uuid.uuid4().hex[:6], check_in=dt.date(2029, 3, 1),
                    check_out=dt.date(2029, 3, 3), category_id=cat, label_id=lb.id)
    db.add(r)
    db.commit()
    try:
        with pytest.raises(FundConflict, match="используется"):
            stays_catalog.delete_label(SqlStayCatalog(db), lb.id)
    finally:
        db.delete(r)
        db.flush()
        db.delete(lb)
        db.commit()


def test_set_escort_unknown_employee(db):
    with pytest.raises(FundError, match="Сотрудник не найден"):
        stays_catalog.set_escort(SqlStayCatalog(db), BAD_ID, True)


def test_get_settings_creates_missing_row(db):
    """Строки настроек нет (пустая схема) — get_settings заводит её сама."""
    row = db.get(StaysSettings, 1)
    assert row is not None
    try:
        db.delete(row)
        db.flush()
        created = stays_catalog.get_settings(SqlStayCatalog(db))
        assert created.id == 1
    finally:
        db.rollback()


def test_save_settings_rejects_bad_values(db):
    with pytest.raises(FundError, match="больше нуля"):
        stays_catalog.save_settings(SqlStayCatalog(db), None, 0, "ОТ")
    with pytest.raises(FundError, match="от 0,1 до 99"):
        stays_catalog.save_settings(SqlStayCatalog(db), 100.0, 8.0, "ОТ")
