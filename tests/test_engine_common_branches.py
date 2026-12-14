"""Ветви общих помощников движка (timesheet/application/engine_common.py): покрытие
окна днём (сутки+, нет строки, код без часов, нет окна), выбор цвета ячейки
(whole_off, смена без цвета, цвет кода, без всего), цвета и карточки кодов Табеля
(нет версии, строки без цвета/не словарь)."""
from __future__ import annotations

import datetime as dt

from app.modules.timesheet.adapters import sql_screens
from app.modules.timesheet.application import engine_common as ec
from app.modules.timesheet.application.catalog import TabelDay
from app.modules.timesheet.domain.settings.defaults import default_settings

DAY = dt.date(2029, 3, 10)
ST = default_settings()
MID = dt.datetime.combine(DAY, dt.time(8, 0), ST.tz)
END16 = dt.datetime.combine(DAY, dt.time(16, 0), ST.tz)


def _row(code="Я", minutes=720) -> TabelDay:
    return TabelDay(employee_id=1, date=DAY, code=code, plan_minutes=minutes)


def test_covers_window_branches():
    end20 = dt.datetime.combine(DAY, dt.time(20, 0), ST.tz)
    assert ec.covers_window(ST, None, DAY, MID, MID + dt.timedelta(hours=23)) is True   # сутки и больше
    assert ec.covers_window(ST, None, DAY, MID, END16) is False                          # нет строки
    assert ec.covers_window(ST, _row("В", 0), DAY, MID, END16) is False                  # код без часов
    assert ec.covers_window(ST, _row("Я", 0), DAY, MID, END16) is False                  # план 0
    assert ec.covers_window(ST, _row("Я", 30), DAY, MID, END16) is False                 # окна нет
    assert ec.covers_window(ST, _row("Я", 720), DAY, MID, end20) is True                 # окно целиком


def test_pick_cell_color_lookup_order():
    work = {("20:00", "08:00"): type("W", (), {"color": ""})()}      # смена без цвета
    colors = {"Я": "#123456"}
    lookups = (work, colors)
    assert ec.pick_cell_color(lookups, None, None, "#0e9aa7") == "#0e9aa7"
    assert ec.pick_cell_color(lookups, ("20:00", "08:00"), "Я") == "#123456"   # смена без цвета
    assert ec.pick_cell_color(lookups, ("07:00", "15:00"), "Я") == "#123456"   # смены нет в словаре
    assert ec.pick_cell_color(lookups, None, "Я") == "#123456"
    assert ec.pick_cell_color(lookups, None, None) is None
    assert ec.pick_cell_color(lookups, None, "В") is None


def test_day_code_colors_filters_and_missing_version(db, monkeypatch):
    assert ec.day_code_colors(db) is not None          # версия есть (демо)
    monkeypatch.setattr(sql_screens, "base_version", lambda db, day: None)
    assert ec.day_code_colors(db) == {}

    ver = type("V", (), {"payload": {"day_code_policy": {
        "Я": {"color": "#111111"}, "В": {"color": ""}, "Х": "не словарь"}}})()
    monkeypatch.setattr(sql_screens, "base_version", lambda db, day: ver)
    assert ec.day_code_colors(db) == {"Я": "#111111"}


def test_day_code_rows_skips_non_dict(db, monkeypatch):
    ver = type("V", (), {"payload": {"day_code_policy": {"Я": {"title": "Явка", "carries_hours": True},
                                                          "Б": "не словарь"}}})()
    monkeypatch.setattr("app.modules.timesheet.adapters.sql_settings.base_version", lambda db, day: ver)
    rows = ec.day_code_rows(db)
    assert "Я" in rows and "Б" not in rows


def test_day_code_rows_without_settings_version(db, monkeypatch):
    """Нет действующей версии справочников — пустой словарь кодов (свежая база)."""
    from app.modules.timesheet.application import engine_common

    monkeypatch.setattr("app.modules.timesheet.adapters.sql_settings.base_version",
                        lambda db, day: None)
    assert engine_common.day_code_rows(db) == {}
