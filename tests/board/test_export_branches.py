"""Ветви печатной шахматки: цвета, поля полосы, изменения объекта, сборка книги
(обрезка по месяцу, «без объекта», OOO/блоки, легенда), гард периода выгрузки."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from app.modules.board.application import chessboard_export as ce
from app.modules.board.interface import readers
from app.modules.stays.application.view_filters import ViewError

D1 = dt.date(2093, 4, 1)
D30 = dt.date(2093, 4, 30)
LO = 2 * D1.toordinal()
HI = 2 * D30.toordinal() + 1


def test_color_normalization():
    assert ce._color("#abc") == "AABBCC"
    assert ce._color("12ab34cd") == "12AB34"
    assert ce._color("мусор") == ce.NEUTRAL


def test_fields_overbooking_label_and_text_cleanup():
    bar = {"surname": "Орлов", "number": "Б-1", "start_pos": LO, "end_pos": HI, "guests_count": 2,
           "status": "confirmed", "overbooked": True, "vip_code": "03",
           "note": "первая\nвторая\tстрока", "label": {"title": "ВИП", "color": "#abc"}}
    fields = dict(ce._fields(bar, "4003"))
    assert fields["Размещение"] == "Овербукинг"
    assert fields["Метка"] == "ВИП"
    assert fields["Примечание"] == "первая вторая строка"
    assert fields["VIP-код"] == "03"


def test_changes_text():
    unit = {"labels": [{"label": "4003"}, {"label": "4004", "from": "2093-04-10"}],
            "categories": [{"code": "TA"}]}
    assert ce._changes(unit) == "Объект:\t4003 → 4004 с 10.04"
    assert ce._changes({"labels": [{"label": "4003"}], "categories": [{"code": "TA"}]}) == ""


def _bar(**kw) -> dict:
    base = {"reservation_id": 1, "unit_id": 10, "start_pos": LO + 2, "end_pos": LO + 6,
            "booking_start_pos": LO + 2, "booking_end_pos": LO + 6, "number": "Б-1",
            "surname": "Орлов", "guests_count": 1, "status": "confirmed", "category_id": 5,
            "vip_code": "", "customer": "", "note": ""}
    return {**base, **kw}


def _data(**kw) -> dict:
    base = {"visibility": "full", "days": [D1.isoformat()],
            "units": [{"unit_id": 10, "label": "4003", "category": "Вилла", "off": [],
                       "labels": [{"label": "4003"}], "categories": [{"category_id": 5, "code": "TA"}]}],
            "bars": [], "holds": [], "blocks": [], "criteria": "тест"}
    return {**base, **kw}


def test_workbook_bars_outside_range_and_unassigned_and_clipped():
    data = _data(bars=[
        _bar(reservation_id=1, start_pos=LO - 10, end_pos=LO - 2),          # целиком до месяца
        _bar(reservation_id=2, unit_id=999, start_pos=LO - 4, end_pos=HI + 4),   # вне фонда, обрезана
    ])
    book = ce._workbook(data, D1, D30)
    labels = [room.label for room in book.rooms]
    assert "Без объекта" in labels                                       # недостающий объект
    room = next(r for r in book.rooms if r.label == "Без объекта")
    assert room.bands[0].text.startswith("‹ ") and room.bands[0].text.endswith(" ›")
    assert len(book.bookings) == 1                                       # чужая бронь не попала


def test_workbook_holds_blocks_off_and_legend():
    data = _data(
        units=[{"unit_id": 10, "label": "4003", "category": "Вилла",
                "off": [(D1.isoformat(), (D1 + dt.timedelta(days=1)).isoformat(), "ремонт")],
                "labels": [{"label": "4003"}], "categories": [{"category_id": 5, "code": "TA"}]}],
        holds=[{"unit_id": 10, "start_pos": LO, "end_pos": LO + 2, "title": "Ремонт"}],
        blocks=[{"unit_id": 10, "start_pos": LO + 4, "end_pos": LO + 6, "title": "Корпоратив"}])
    book = ce._workbook(data, D1, D30)
    assert book.legend["OOO"] == ce.OOO and book.legend["Блок"] == ce.BLOCK
    assert book.legend["Вне фонда или фильтра"] == "D9E0E7"
    texts = [f[0] for band in book.rooms[0].bands for f in band.fields]
    assert "Причина" in texts and "Название" in texts


def test_workbook_occupancy_hides_titles_and_default_legend():
    data = _data(visibility="occupancy",
                 holds=[{"unit_id": 10, "start_pos": LO, "end_pos": LO + 2, "title": "Ремонт"}])
    book = ce._workbook(data, D1, D30)
    texts = [f[0] for band in book.rooms[0].bands for f in band.fields]
    assert "Причина" not in texts                                        # уровень без названий
    assert book.headings[0] == "Объект"                                  # без колонок брони и гостя
    empty = ce._workbook(_data(), D1, D30)
    assert empty.legend == {"Бронь без метки": ce.NEUTRAL, "OOO": ce.OOO, "Блок": ce.BLOCK}


def test_export_view_requires_single_month(db):
    with pytest.raises(ViewError, match="выберите один месяц"):
        ce.export_view(readers.view_export(db), SimpleNamespace(), D1 + dt.timedelta(days=4), D30, None, "xlsx")
