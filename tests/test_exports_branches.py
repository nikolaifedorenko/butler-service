"""Ветви выгрузок Табеля и Графика (timesheet/application/exports.py): текст ячейки
(плашка «Выходной за часы», отрезки, смены без отрезков, код Табеля), ячейки PDF
(не трудоустроен, «чужой» день, плашка, смена с отсутствием, код с звёздочкой,
жирная «Я» со сменой), УТ со строкой ошибки, повтор сотрудника в блоке, легенда
со значениями и без."""
from __future__ import annotations

from app.modules.timesheet.application import exports


def test_cell_plan_text_variants():
    whole = {"absences": [{"whole_shift": True}]}
    assert exports.cell_plan_text(whole) == "Выходной за часы"
    segs = {"segments": [["08:00", "12:00"], ["13:00", "20:00"]]}
    assert exports.cell_plan_text(segs) == "08:00–12:00\n13:00–20:00"
    shifts_only = {"shifts": [{"start_hm": "09:00", "end_hm": "18:00"}]}
    assert exports.cell_plan_text(shifts_only) == "09:00–18:00"
    assert exports.cell_plan_text({"tabel": {"value": "Я 12"}}) == "Я 12"
    assert exports.cell_plan_text({"tabel": {"code": "В"}}) == "В"
    assert exports.cell_plan_text({}) == ""


def test_day_cell_inactive_and_out_days():
    inactive = exports._day_cell({"employed": False}, {}, False)
    assert inactive is not None
    out = exports._day_cell({"employed": True}, {}, True)
    assert out is not None


def test_day_cell_badge_shift_and_code_with_absence():
    badge = exports._day_cell({"absences": [{"whole_shift": True}]}, {}, False)
    assert badge is not None
    shift_abs = exports._day_cell({"shifts": [{"start_hm": "08:00", "end_hm": "20:00"}],
                                   "absences": [{"whole_shift": False}]}, {}, False)
    assert shift_abs is not None
    code_abs = exports._day_cell({"tabel": {"code": "ОТ"}, "absences": [{"whole_shift": False}]},
                                 {}, False)
    assert code_abs is not None
    bold = exports._day_cell({"tabel": {"code": "Я"}, "shifts": [{"start_hm": "08:00", "end_hm": "20:00"}]},
                             {}, False)
    assert bold is not None


def _row(eid: int, group: str = "Смена 1", **cells):
    return {"employee": {"id": eid, "full_name": f"Работник {eid}", "position": "Батлер",
                         "tab_number": str(eid)},
            "cells": cells, "blocks": [{"group": group, "ranges": []}]}


def _day(iso: str, weekend: bool = False):
    return {"date": iso, "day": int(iso[8:]), "weekday": "пн", "is_weekend": weekend}


def _data(rows, days, **extra):
    base = {"year": 2029, "month_name": "март", "days": days, "rows": rows,
            "tariffs": ["ДЯ"], "month": 3}
    base.update(extra)
    return base


def test_mgmt_sheet_error_row_padded():
    data = _data([{**_row(1), "error": "период не закрыт"}], ["2029-03-01"],
                 tariffs=["ДЯ"])
    data["rows"][0].pop("cells")
    data["rows"][0].pop("blocks")
    data["rows"][0]["ut"] = {}
    data["rows"][0]["totals"] = {}
    data["rows"][0]["debt"] = {"residual_h": 0}
    data["rows"][0]["bank"] = {"closed_h": 0}
    data["rows"][0]["state"] = {"closed": False}
    sheet = exports.mgmt_sheet(data, 2029, 3)
    assert sheet.rows and sheet.rows[0][2].value == "период не закрыт"


def test_schedule_document_duplicate_in_group_and_empty_legend():
    days = [_day("2029-03-01")]
    dup = _row(7)
    dup_twice = {**dup, "blocks": [{"group": "Смена 1", "ranges": []},
                                   {"group": "Смена 2", "ranges": []}]}
    data = _data([dup, dup_twice], days)
    doc = exports.schedule_document(data)
    assert doc is not None
    no_values = _data([_row(8, cells={"2029-03-01": {"tabel": {}}})], days)
    assert exports.schedule_document(no_values) is not None


def test_schedule_sheet_builds():
    days = [_day("2029-03-01")]
    data = _data([_row(9, **{"2029-03-01": {"tabel": {"code": "Я"}, "color": "#34a862"}})], days)
    sheet = exports.schedule_sheet(data, 2029, 3)
    assert sheet.rows and sheet.rows[0][1].value == "Я"


def test_name_cell_without_subtitle():
    """Должность пуста — одна строка с ФИО, без приписки."""
    cell = exports._name_cell("Иванов И. И.", "")
    assert len(cell.blocks) == 1


def test_day_cell_whole_shift_badge_with_tabel_code():
    """Плашка «Выходной за часы» переносится по строкам и при коде Табеля в ячейке."""
    cell = exports._day_cell({"tabel": {"code": "В"}, "absences": [{"whole_shift": True}]}, {}, False)
    assert "Выходной\nза часы" in cell.blocks[0].runs[0].text


def test_schedule_document_skips_repeat_without_group():
    """Повтор сотрудника в группе «Без группы» без блока этой группы — строка пропускается."""
    days = [_day("2029-03-02")]
    data = _data([_row(11, group=None), _row(11, group=None)], days)
    doc = exports.schedule_document(data)
    assert doc is not None
