"""Ветви подготовки движка при старте (timesheet/bootstrap.py): перенос старых
правил округления (шаг не делит 60, битое значение — пропуск), отсутствующая
таблица Табеля, дозапись app-полей кодов в сохранённые версии, заполнение
пустого Табеля из циклов."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from sqlalchemy import delete, select

from app.core.settings_store import Setting
from app.modules.people.application import Employee
from app.modules.timesheet import bootstrap as tsb
from app.modules.timesheet.application.catalog import EngineSettingsVersion


def test_initial_payload_carries_legacy_rules_safely(db):
    db.add_all([Setting(key="round_step_min", value="7"),        # 7 не делит 60 → 60
                Setting(key="grace_minutes", value="abc"),        # битое → пропуск правила
                Setting(key="count_early_arrival", value="1")])
    db.commit()
    try:
        payload = tsb._initial_payload(db)
        assert payload["step_minutes"] == 60
        assert payload["late_limit_minutes"] == 5      # битое grace_minutes не перезаписало дефолт
    finally:
        db.execute(delete(Setting).where(Setting.key.in_(("round_step_min", "grace_minutes",
                                                          "count_early_arrival"))))
        db.commit()


def test_initial_payload_keeps_dividing_step(db):
    db.add_all([Setting(key="round_step_min", value="30"), Setting(key="grace_minutes", value="10")])
    db.commit()
    try:
        payload = tsb._initial_payload(db)
        assert payload["step_minutes"] == 30
        assert payload["late_limit_minutes"] == 10
    finally:
        db.execute(delete(Setting).where(Setting.key.in_(("round_step_min", "grace_minutes"))))
        db.commit()


def test_used_codes_without_tabel_table(db, monkeypatch):
    import sqlalchemy

    monkeypatch.setattr(sqlalchemy, "inspect", lambda bind: SimpleNamespace(has_table=lambda name: False))
    assert tsb._used_codes(db) == set()


def test_apply_code_app_defaults_patches_saved_versions(db):
    ver = EngineSettingsVersion(valid_from=dt.date(2029, 1, 1),
                                payload={"day_code_policy": {"Я": {}, "Б": "мусор"}},  # не словарь — пропуск
                                note="тест", created_by_name="тест")
    db.add(ver)
    db.commit()
    try:
        patched = tsb.apply_code_app_defaults(db)
        assert patched == 1
        row = ver.payload["day_code_policy"]["Я"]
        assert row["punch_in"] is True and "doc_type" in row
    finally:
        db.execute(delete(EngineSettingsVersion).where(EngineSettingsVersion.id == ver.id))
        db.commit()


def test_bootstrap_engine_fills_empty_timesheet(fresh_database):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.db import Base

    engine = create_engine(fresh_database)
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as s:
            s.add(Employee(full_name="Бутстрап Тест", schedule_group="Смена 1",
                           hired_at=dt.date(2029, 1, 1)))
            s.flush()
            tsb.bootstrap_engine(s, first=dt.date(2029, 1, 1), last=dt.date(2029, 1, 10))
            assert s.scalar(select(EngineSettingsVersion.id)) is not None
            s.commit()
    finally:
        engine.dispose()
