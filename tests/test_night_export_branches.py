"""Ветви документа ночного отчёта (night/application/night_export.py): закрытая
область в шапке блока, состояния каров (без тента/мусор/не убран), пустые
замечания смены, повторные попытки и ошибки отправок службам, перехваты областей,
отсутствующий отчёт при выгрузке."""
from __future__ import annotations

import datetime as dt
import io

import pytest
from docx import Document

from app.modules.night.adapters.orm import NightAreaSection, NightReport
from app.modules.night.application.night_export import (
    build_docx,
    render_night_report_docx,
)
from app.modules.night.application.shift import export_source

DAY = dt.date(2029, 1, 15)
BAD_ID = 10**9 + 7


def _item(**kw) -> dict:
    base = {"id": 1, "text": "Пункт проверки", "answer_title": "ОК", "comment": "",
            "answered_by_name": "", "answered_at": None, "service_name": None}
    base.update(kw)
    return base


def _area(**kw) -> dict:
    base = {"is_cars": False, "zone_name": "Зона А", "category": "вилла", "name": "Вилла 1",
            "status": "taken", "taken_by_name": "Иванов", "taken_at": "2029-01-15T20:05",
            "closed_at": None, "items": [_item()]}
    base.update(kw)
    return base


def _car(**kw) -> dict:
    base = {"checked_at": "2029-01-15T21:00", "car_number": "7", "checker_name": "Иванов",
            "found": True, "found_location": "", "location": "", "moved": False,
            "charge": "full", "on_charge": False, "condition": "ok", "trash": False,
            "clean": True, "canopy": True, "comment": "", "photos": []}
    base.update(kw)
    return base


def _data(**kw) -> dict:
    base = {"date_obj": DAY, "shift_label": "ночная", "close_reason": "", "reopened_at": None,
            "deadline": "2029-01-16T08:00", "result_title": "", "status": "open",
            "progress": {"done": 0, "total": 1}, "cars_step_done": False,
            "areas": [_area()], "car_checks": [], "interceptions": []}
    base.update(kw)
    return base


def _doc_text(content: bytes) -> str:
    doc = Document(io.BytesIO(content))
    return ("\n".join(p.text for p in doc.paragraphs)
            + "\n" + "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells))


def test_closed_area_shows_close_time():
    out = build_docx(_data(areas=[_area(closed_at="2029-01-15T22:00")]), {})
    assert "закрыта 2029-01-15 22:00" in _doc_text(out)


def test_car_state_bits_rendered():
    out = build_docx(_data(car_checks=[_car(canopy=False, trash=True, clean=False)]), {})
    text = _doc_text(out)
    assert "без тента" in text and "мусор" in text and "не убран" in text


def test_no_defects_note():
    out = build_docx(_data(), {}, defects={"items": [], "counts": {}})
    assert "Замечаний нет" in _doc_text(out)


def test_dispatch_attempts_and_error_rendered():
    out = build_docx(_data(), {}, dispatches=[{
        "ts": "2029-01-15T21:30", "actor_name": "Громова", "recipient_name": "Техслужба",
        "channel_title": "Telegram", "target": "@tech", "items_count": 2, "media_count": 1,
        "status": "failed", "status_title": "ошибка", "attempts": 3, "error": "тайм-аут сети"}])
    text = _doc_text(out)
    assert "(попыток: 3)" in text and "тайм-аут сети" in text


def test_interceptions_block_rendered():
    out = build_docx(_data(interceptions=[{
        "ts": "2029-01-15T21:10", "area_name": "Вилла 1",
        "from_user_name": "Иванов", "to_user_name": "Петров"}]), {})
    text = _doc_text(out)
    assert "Перехваты областей" in text and "Иванов → Петров" in text


def test_render_unknown_report(db):
    with pytest.raises(KeyError, match="Отчёт не найден"):
        render_night_report_docx(export_source(db), BAD_ID)


def test_render_report_with_unrecognized_area_status(db):
    report = NightReport(
        date=DAY,
        areas=[NightAreaSection(name="Архивная область", zone_name="Зона А", status="archived")],
    )
    db.add(report)
    db.flush()
    assert "Архивная область" in _doc_text(render_night_report_docx(export_source(db), report.id))
