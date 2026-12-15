"""Ветви engine_settings: версии справочников, гранулярность периодов, модификаторы дня,
«Обзор» (здоровье настроек) и источники правил «Проверителя». Дальние даты (2093+), свои
строки удаляются за собой."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict, NotFound, Validation
from app.core.identity import User
from app.modules.people.models import Employee
from app.modules.timesheet.adapters.orm import (
    DayModifier,
    DoublePayDay,
    EngineSettingsVersion,
    PeriodClosing,
    VipDoublePay,
)
from app.modules.timesheet.adapters.settings_codec import to_payload
from app.modules.timesheet.adapters.sql_settings import SCOPE_GROUPS
from app.modules.timesheet.application import engine_settings as es
from app.modules.timesheet.composition import settings_ports
from app.modules.timesheet.domain.settings.defaults import default_settings
from app.modules.timesheet.domain.types.entities import Period


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _version(db, valid_from: dt.date, payload=None, note: str = "", by: str = "тест") -> EngineSettingsVersion:
    v = EngineSettingsVersion(valid_from=valid_from,
                              payload=payload if payload is not None else to_payload(default_settings()),
                              note=note, created_by_name=by)
    db.add(v)
    db.commit()
    return v


def _modifier(db, **kw) -> DayModifier:
    m = DayModifier(**kw)
    db.add(m)
    db.commit()
    return m


def _drop(db, *rows) -> None:
    db.rollback()
    for row in rows:
        db.execute(delete(type(row)).where(type(row).id == row.id))
    db.commit()


# ── версии справочников ──────────────────────────────────────────────────────

def test_version_note_of_system_seed():
    ver = SimpleNamespace(created_by_name="system",
                          note="Стартовое наполнение CFG-* (спецификация v7.1)")
    assert es._version_note(ver) == "Начальные настройки"
    assert es._version_note(SimpleNamespace(created_by_name="кто-то", note="правка")) == "правка"


def test_current_unknown_version_is_404(db):
    with pytest.raises(NotFound, match="Публикация справочников не найдена"):
        es.current(settings_ports(db), version_id=10 ** 9)


def test_base_version_lock_conflict_without_versions(db, monkeypatch):
    monkeypatch.setattr(db, "scalar", lambda *a, **k: None)
    with pytest.raises(Conflict, match="Настройки изменились"):
        es.lock_and_check_base_version(settings_ports(db), 5)


def test_guard_removed_codes_edges(db):
    # версии, которую сменяет новая, ещё нет — сверять не с чем
    es.guard_removed_day_codes({"day_code_policy": {}}, settings_ports(db), dt.date(1999, 1, 1))
    # прежняя версия с испорченным справочником кодов — тоже пропускаем
    broken = _version(db, dt.date(2093, 6, 1), payload={"day_code_policy": 5})
    try:
        es.guard_removed_day_codes({"day_code_policy": {}}, settings_ports(db), dt.date(2093, 6, 2))
    finally:
        _drop(db, broken)
    # изъятый код, которого нет в Табеле, — можно
    own = _version(db, dt.date(2093, 6, 3),
                   payload={"day_code_policy": {"ТЕСТКОД": {"carries_hours": False,
                                                            "accepts_ut": False, "counts_in_ut": False}}})
    try:
        es.guard_removed_day_codes({"day_code_policy": {}}, settings_ports(db), dt.date(2093, 6, 4))
    finally:
        _drop(db, own)


def test_publish_rejects_broken_policy_and_normalizes_color(db, admin):
    payload = to_payload(default_settings())
    payload["day_code_policy"]["Я"] = "не словарь"          # кодек отклоняет раньше цветовой сверки
    with pytest.raises(Validation, match="Некорректный формат настроек"):
        es.publish(settings_ports(db), admin, es.SettingsIn(valid_from=dt.date(2093, 7, 1), payload=payload))
    payload = to_payload(default_settings())
    payload["day_code_policy"]["Я"]["color"] = "красный"
    with pytest.raises(Validation, match="Цвет кода Табеля"):
        es.publish(settings_ports(db), admin, es.SettingsIn(valid_from=dt.date(2093, 7, 1), payload=payload))
    payload["day_code_policy"]["Я"]["color"] = "#AABBCC"
    out = es.publish(settings_ports(db), admin, es.SettingsIn(valid_from=dt.date(2093, 7, 1), payload=payload))
    ver = db.get(EngineSettingsVersion, out["id"])
    try:
        assert ver.payload["day_code_policy"]["Я"]["color"] == "#aabbcc"
    finally:
        _drop(db, ver)


# ── гранулярность ────────────────────────────────────────────────────────────

def test_granularity_fallbacks(db, monkeypatch):
    assert es._granularity(settings_ports(db), dt.date(1999, 1, 1)) == "month"      # версий ещё нет

    class BadGet(dict):
        def get(self, *a, **k):
            raise TypeError("повреждено")

    monkeypatch.setattr("app.modules.timesheet.composition.base_version", lambda _db, _on: SimpleNamespace(payload=BadGet()))
    assert es._granularity(settings_ports(db), dt.date(2093, 1, 1)) == "month"


def test_period_end_of_halves():
    assert es._period_end_of(dt.date(2093, 1, 16), "half_month") == dt.date(2093, 1, 31)
    assert es._period_end_of(dt.date(2093, 1, 1), "half_month") == dt.date(2093, 1, 15)
    assert es._period_end_of(dt.date(2093, 1, 1), "month") == dt.date(2093, 1, 31)


def test_guard_granularity_with_boundary_and_matching_closing(db):
    emp_id = db.scalar(select(Employee.id).limit(1))
    half = to_payload(default_settings())
    half["period_granularity"] = "half_month"
    boundary = _version(db, dt.date(2093, 5, 10), payload=half)
    closing = PeriodClosing(employee_id=emp_id, period_start=dt.date(2093, 5, 1),
                            period_end=dt.date(2093, 5, 15))
    db.add(closing)
    db.commit()
    try:
        es._guard_granularity_change(settings_ports(db), dt.date(2093, 5, 1), "half_month")   # обе половины доступны
    finally:
        _drop(db, closing, boundary)


# ── модификаторы дня ─────────────────────────────────────────────────────────

def test_list_modifiers_of_month(db):
    day_row = _modifier(db, name="double_overtime", value="1", date=dt.date(2093, 7, 12),
                        created_by_name="тест")
    period_row = _modifier(db, name="pays_overtime", value="0", period_start=dt.date(2093, 7, 1),
                           group="Смена 1")
    other_month = _modifier(db, name="double_overtime", value="1", date=dt.date(2093, 8, 1))
    try:
        rows = es.list_modifiers(settings_ports(db), 2093, 7)
        mine = {r["id"]: r for r in rows}
        assert mine[day_row.id]["date"] == "2093-07-12" and mine[day_row.id]["title"] == "Двойные переработки"
        assert mine[period_row.id]["period_start"] == "2093-07-01" and mine[period_row.id]["group"] == "Смена 1"
        assert other_month.id not in mine
    finally:
        _drop(db, day_row, period_row, other_month)


def test_add_modifier_validation(db, admin):
    with pytest.raises(Validation, match="Значение: 1 / 0"):
        es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="double_overtime", value="auto",
                                                 date=dt.date(2093, 7, 1)))
    with pytest.raises(Validation, match="сотрудник ИЛИ группа"):
        es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="double_overtime", value="1", employee_id=1,
                                                 group="Смена 1", date=dt.date(2093, 7, 1)))


def test_add_modifier_conflict_and_neighbours(db, admin):
    first = es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="double_overtime", value="1",
                                                     group="Смена 1", date=dt.date(2093, 7, 10)))
    try:
        # тот же уровень, другой день — не конфликт
        second = es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="double_overtime", value="0",
                                                          group="Смена 1", date=dt.date(2093, 7, 11)))
        # другая форма области (сотрудник вместо группы) — не конфликт
        third = es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="double_overtime", value="1",
                                                         employee_id=1, date=dt.date(2093, 7, 10)))
        # тот же сотрудник, но периодная форма — формы различаются, конфликта нет
        fourth = es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="double_overtime", value="0",
                                                          employee_id=1,
                                                          period_start=dt.date(2093, 7, 1)))
        # тот же сотрудник и тот же день — конфликт
        with pytest.raises(es.ModifierConflict):
            es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="double_overtime", value="0",
                                                     employee_id=1, date=dt.date(2093, 7, 10)))
        # периодная форма того же имени: пересечение периодов — конфликт
        es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="pays_overtime", value="1",
                                                 group="Смена 1", period_start=dt.date(2093, 7, 1)))
        with pytest.raises(es.ModifierConflict) as refused:
            es.add_modifier(settings_ports(db), admin, es.ModifierIn(name="pays_overtime", value="0",
                                                     group="Смена 1", period_start=dt.date(2093, 7, 1)))
        assert refused.value.detail["conflict_with"]["group"] == "Смена 1"
        rows = list(db.scalars(select(DayModifier).where(
            DayModifier.id.in_([first, second, third, fourth]))))
        rows.append(db.scalar(select(DayModifier).where(
            DayModifier.name == "pays_overtime", DayModifier.period_start == dt.date(2093, 7, 1))))
        _drop(db, *rows)
    finally:
        db.rollback()


def test_conflicting_direct_arcs(db):
    row = _modifier(db, name="plan_equals_fact", value="auto", employee_id=1,
                    period_start=dt.date(2093, 8, 1))
    try:
        data = es.ModifierIn(name="plan_equals_fact", value="1", employee_id=1,
                             period_start=dt.date(2093, 8, 16))
        # period=None (защитная ветвь) и непересекающиеся половины месяца — конфликта нет
        assert es._conflicting(settings_ports(db), data, None, "half_month") is None
        assert es._conflicting(settings_ports(db), data, Period(dt.date(2093, 8, 16), dt.date(2093, 8, 31)),
                               "half_month") is None
        same = es.ModifierIn(name="plan_equals_fact", value="1", employee_id=1,
                             period_start=dt.date(2093, 8, 1))
        assert es._conflicting(settings_ports(db), same, Period(dt.date(2093, 8, 1), dt.date(2093, 8, 15)),
                               "half_month").id == row.id
    finally:
        _drop(db, row)


def test_mod_value_helpers():
    assert es._mod_value_text("double_overtime", "странное") == "странное"
    assert es._mod_value_raw("yes") == "1" and es._mod_value_raw("no") == "0"
    assert es._mod_value_raw(True) == "1" and es._mod_value_raw(False) == "0"
    assert es._mod_value_raw("auto") == "auto"


# ── «Обзор» ──────────────────────────────────────────────────────────────────

def test_health_with_broken_payload(db):
    # значение-не-словарь в windows: кодек падает TypeError — «Справочники повреждены»
    ver = _version(db, dt.date.today(), payload={"windows": {"Я": 5}})
    try:
        out = es.health(settings_ports(db))
        assert any(c["code"] == "CHK-PAYLOAD" for c in out["checks"])
    finally:
        _drop(db, ver)


@pytest.mark.filterwarnings("error::sqlalchemy.exc.SADeprecationWarning")
def test_health_with_config_error_and_upcoming_rules(db):
    emp_id = db.scalar(select(Employee.id).limit(1))
    payload = to_payload(default_settings())
    payload["step_minutes"] = 7                                  # CHK-STEP-DIVIDES-60
    ver = _version(db, dt.date.today(), payload=payload)
    upcoming_ver = _version(db, dt.date.today() + dt.timedelta(days=30), note="Будущая версия")
    future_day = _modifier(db, name="double_overtime", value="1",
                           date=dt.date.today() + dt.timedelta(days=3), employee_id=emp_id)
    future_group = _modifier(db, name="pays_overtime", value="0",
                             date=dt.date.today() + dt.timedelta(days=4), group="Смена 1")
    future_all = _modifier(db, name="counts_in_ut", value="1",
                           date=dt.date.today() + dt.timedelta(days=5))
    try:
        out = es.health(settings_ports(db))
        assert any(c["code"] == "CHK-STEP-DIVIDES-60" and c["screen"] == "calc" for c in out["checks"])
        assert any(u["kind"] == "version" and u["text"] == "Будущая версия" for u in out["upcoming"])
        name = db.scalar(select(Employee.full_name).where(Employee.id == emp_id))
        rules = [u for u in out["upcoming"] if u["kind"] == "rule"]
        assert any(name in r["text"] for r in rules)
        assert any("группа «Смена 1»" in r["text"] for r in rules)
        assert any(r["text"].endswith(", все") for r in rules)
    finally:
        _drop(db, future_day, future_group, future_all, upcoming_ver, ver)


def test_app_checks_group_window_and_no_employees(db, monkeypatch):
    out = es._app_checks(settings_ports(db), {"groups": ["ГруппаНикогоНеИспользует"],
                              "day_code_policy": {"Я": {"carries_hours": True}}, "windows": {}},
                         dt.date.today())
    codes = {c["code"] for c in out}
    assert "APP-GROUP-UNUSED" in codes and "APP-CODE-NO-WINDOW" in codes

    real_scalars = db.scalars

    def without_employees(stmt, *a, **k):
        descriptions = getattr(stmt, "column_descriptions", [])
        if descriptions and descriptions[0].get("entity") is Employee:
            return iter([])
        return real_scalars(stmt, *a, **k)

    monkeypatch.setattr(db, "scalars", without_employees)
    out = es._app_checks(settings_ports(db), {"groups": []}, dt.date.today())
    assert not [c for c in out if c["code"] == "APP-EMP-NO-VALUE"]


# ── «Проверитель»: источник правила ──────────────────────────────────────────

def _entry(**kw) -> SimpleNamespace:
    base = {"name": "double_overtime", "employee_id": None, "group": "", "day": None, "period": None}
    return SimpleNamespace(**{**base, **kw})


def test_rule_source_paths(db):
    day = dt.date(2093, 9, 20)
    shift_day = dt.date(2093, 9, 22)
    other_day = _modifier(db, name="plan_equals_fact", value="auto", date=dt.date(2093, 9, 21))
    shift = SCOPE_GROUPS["shift"][0]
    cal_week5 = DoublePayDay(date=day, scope="week5", note="пятидневка")
    cal_shift = DoublePayDay(date=shift_day, scope="shift", note="праздник")
    db.add_all([cal_week5, cal_shift])
    db.commit()
    emp_id = db.scalar(select(Employee.id).limit(1))
    vip = VipDoublePay(employee_id=emp_id, start_date=dt.date(2093, 9, 1),
                       end_date=dt.date(2093, 9, 30), note="ВИП-визит")
    db.add(vip)
    db.commit()
    try:
        # ручное правило: запись того же имени и дня — источник «Отдельное правило»
        source = es._rule_source(settings_ports(db), _entry(name="plan_equals_fact", day=other_day.date), other_day.date)
        assert source["kind"] == "rule" and source["id"] == other_day.id
        # ручное правило на другой день не подходит; не double_overtime — сразу «из справочников»
        source = es._rule_source(settings_ports(db), _entry(name="plan_equals_fact", day=day), day)
        assert source["kind"] == "static"
        # календарь: свой охват отвечает
        source = es._rule_source(settings_ports(db), _entry(group=shift, day=shift_day), shift_day)
        assert source["kind"] == "calendar" and "праздник" in source["text"]
        # календарь есть, охват не подошёл, сотрудника нет — «из справочников»
        source = es._rule_source(settings_ports(db), _entry(group=shift, day=day), day)
        assert source["kind"] == "static"
        # ВИП-период сотрудника
        source = es._rule_source(settings_ports(db), _entry(employee_id=emp_id, day=day), day)
        assert source["kind"] == "vip" and "ВИП" in source["text"]
        # сотрудник вне ВИП-периода — «из справочников»
        away = dt.date(2093, 10, 20)
        source = es._rule_source(settings_ports(db), _entry(employee_id=emp_id, day=away), away)
        assert source["kind"] == "static"
    finally:
        _drop(db, other_day, cal_week5, cal_shift, vip)
