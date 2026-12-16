"""Ветви Excel-шахматки (exchange/adapters/chessboard.py): полоса вне окна не
занимает дорожку, примечание об изменении объекта — в ячейке объекта, полоса
одной половины суток не объединяет ячеек, пустая выгрузка говорит о пустом фильтре."""
from __future__ import annotations

import datetime as dt
from io import BytesIO

from openpyxl import load_workbook

from app.modules.exchange.adapters.chessboard import Band, Chessboard, Room, _band_lanes, write

FIRST = dt.date(2029, 2, 1)
SLOT = 2 * FIRST.toordinal()          # AM первого дня


def _book(rooms):
    return Chessboard([FIRST], rooms, {}, ["Объект"], [[room.label] for room in rooms])


def test_band_lanes_skips_bands_outside_window():
    """Полоса целиком до или после окна не занимает дорожку — в сетке её нет."""
    bands = [Band(SLOT, SLOT + 1, "Внутри", "A9C5F4", []),
             Band(SLOT - 10, SLOT - 9, "До окна", "F1B9C0", []),
             Band(SLOT + 20, SLOT + 21, "После окна", "F1B9C0", [])]
    lanes = _band_lanes(bands, SLOT, SLOT + 3)
    assert [band.text for lane in lanes for band, _lo, _hi in lane] == ["Внутри"]


def test_room_changes_become_label_note():
    """Изменение объекта в течение периода — примечание к ячейке объекта."""
    _content, notes = write(_book([Room("=4003", "VEG", [], changes="было: 4001")]))
    assert "было: 4001" in notes.values()


def test_single_half_band_is_written_without_merge():
    """Полоса одной половины суток — одна ячейка без объединения."""
    workbook, _notes = write(_book([Room("=4003", "VEG", [Band(SLOT + 1, SLOT + 1, "Половина", "A9C5F4", [])])]))
    sheet = load_workbook(BytesIO(workbook))["Шахматка"]
    cell = next(c for row in sheet.iter_rows() for c in row if c.value == "Половина")
    assert all(cell.coordinate not in str(r) for r in sheet.merged_cells)


def test_export_without_rooms_says_filter_empty():
    """Ни один объект не прошёл фильтр — честная строка вместо пустого листа."""
    workbook, _notes = write(Chessboard([FIRST], [], {}, ["Объект"], []))
    sheet = load_workbook(BytesIO(workbook))["Шахматка"]
    assert any(c.value == "Объектов по фильтру нет" for row in sheet.iter_rows() for c in row)


def test_public_workbook_keeps_overlaps_and_omits_private_notes():
    from app.modules.exchange.application import chessboard

    bands = [Band(SLOT, SLOT + 1, "А", "A9C5F4", [("Гость", "Иванов")]),
             Band(SLOT, SLOT, "Б", "F1B9C0", [])]
    board = _book([Room("101", "Люкс", bands), Room("102", "Люкс")])
    board.legend = {"Заезд": "A9C5F4"}
    board.criteria = "Тест"
    data, notes = chessboard.write(board, include_notes=False)
    book = load_workbook(BytesIO(data))
    sheet = book.active
    assert notes == {} and sheet["B7"].comment is None
    assert sheet["B6"].value == "Б" and sheet["B7"].value == "А"
    assert sheet["A8"].value == "102"
    assert "A6:A7" in sheet.merged_cells and "B7:C7" in sheet.merged_cells
    assert "Тест" in sheet["B2"].value
    assert book["Легенда"]["B3"].value == "Заезд"
