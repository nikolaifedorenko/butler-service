"""Ветви базового цикла графика: настройки объекта, проверка индивидуального шаблона,
эффективный шаблон сотрудника, рабочий день по циклу."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete

from app.modules.people.application import Employee
from app.modules.timesheet.application import base_schedule as bs
from app.modules.timesheet.application.catalog import BlockAssignment
from app.modules.timesheet.composition import schedule_config


def test_load_base_config_defaults_and_overrides(db):
    from app.modules.timesheet.adapters.orm import BaseScheduleConfig

    saved = db.get(BaseScheduleConfig, 1)
    db.execute(delete(BaseScheduleConfig).where(BaseScheduleConfig.id == 1))
    db.flush()
    assert bs.load_base_config(schedule_config(db))["cycle"] == "2/2"                    # строки ещё нет — умолчания
    db.rollback()
    assert db.get(BaseScheduleConfig, 1) is not None or saved is None
    bs.save_base_config(schedule_config(db), {"cycle": "", "anchor": "", "groups": {"Администрация": {"value": "Я 8"}}})
    cfg = bs.load_base_config(schedule_config(db))
    assert cfg["cycle"] == "2/2" and cfg["anchor"] == "2024-01-01"      # пустое — умолчания
    assert list(cfg["groups"]) == ["Пятидневка"]                        # старые названия нормализуются
    bs.save_base_config(schedule_config(db), {"cycle": "3/3", "anchor": "2024-05-05", "groups": {}})
    cfg = bs.load_base_config(schedule_config(db))
    assert cfg["cycle"] == "3/3" and cfg["anchor"] == "2024-05-05"
    db.rollback()                                                       # прежняя строка вернётся


def test_validate_pattern_label_branches():
    with pytest.raises(ValueError, match="Неизвестный тип шаблона"):
        bs.validate_pattern_label({"kind": "квартальный"})
    with pytest.raises(ValueError, match="хотя бы один выходной"):
        bs.validate_pattern_label({"kind": "week5"})
    with pytest.raises(ValueError, match="максимум три"):
        bs.validate_pattern_label({"kind": "week5", "off_weekdays": [1, 2, 3, 4]})
    assert bs.validate_pattern_label({"kind": "week5", "off_weekdays": [6, 5], "value": "Я 8"}) == \
        "Пятидневка, выходные: сб, вс, значение Я 8"
    assert bs.validate_pattern_label({"kind": "cycle", "cycle": "custom:РРВВ"}) == "Цикл «РРВВ»"
    assert bs.validate_pattern_label({"kind": "cycle", "cycle": "3/3"}) == "Цикл 3/3"
    with pytest.raises(ValueError, match="3/3, 1/3, 4/2"):
        bs.validate_pattern_label({"kind": "cycle", "cycle": "х"})
    with pytest.raises(ValueError, match="и рабочие, и выходные"):
        bs.validate_pattern_label({"kind": "cycle", "cycle": "0/3"})
    assert bs.validate_pattern_label({"kind": "manual"}) == \
        "Ячейки заполняются вручную (автоматически график не строится)"
    assert bs.validate_pattern_label({"kind": "base"}) == "Базовый цикл объекта"


def test_pattern_for_date_week5_default_days(db):
    emp = Employee(full_name="Цикл Ветки " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    db.add(BlockAssignment(employee_id=emp.id, group="Пятидневка", start_date=dt.date(2093, 1, 1),
                           end_date=None, pattern={"kind": "week5"}))
    db.commit()
    try:
        pat = bs.pattern_for_date(schedule_config(db), emp, dt.date(2093, 2, 10), cfg={"groups": {}})
        assert pat["kind"] == "week5" and pat["off_weekdays"] == [5, 6]
    finally:
        db.rollback()
        db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
        db.execute(delete(Employee).where(Employee.id == emp.id))
        db.commit()


def test_working_flag_branches():
    cfg = {"cycle": "2/2", "anchor": "2024-01-01"}
    saturday = next(dt.date(2093, 2, 9) + dt.timedelta(days=i)
                    for i in range(7) if (dt.date(2093, 2, 9) + dt.timedelta(days=i)).weekday() == 5)
    monday = saturday + dt.timedelta(days=2)
    assert bs.working_flag(cfg, {"kind": "week5", "off_weekdays": [5, 6]}, saturday) is False
    assert bs.working_flag(cfg, {"kind": "week5", "off_weekdays": [5, 6]}, monday) is True
    # битая опорная дата — умолчание, фаза считается
    assert isinstance(bs.working_flag({"cycle": "2/2", "anchor": "не дата"}, {"kind": "base"},
                                      dt.date(2093, 2, 10)), bool)
    # произвольный цикл
    assert bs.working_flag(cfg, {"kind": "cycle", "cycle": "custom:РВ"}, dt.date(2024, 1, 1)) is True
    assert bs.working_flag(cfg, {"kind": "cycle", "cycle": "custom:РВ"}, dt.date(2024, 1, 2)) is False
    with pytest.raises(ValueError, match="Некорректный цикл"):
        bs.working_flag({"cycle": "х", "anchor": "2024-01-01"}, {"kind": "base"}, dt.date(2093, 2, 10))
    with pytest.raises(ValueError, match="Некорректный цикл"):
        bs.working_flag({"cycle": "0/2", "anchor": "2024-01-01"}, {"kind": "base"}, dt.date(2093, 2, 10))
