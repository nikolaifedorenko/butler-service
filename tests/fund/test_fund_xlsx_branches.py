"""Ветви разбора файла фонда (application/fund_xlsx.py): пустые строки листов,
категория без кода/названия, вес не число, флаг без названия, повтор колонки флага,
первая колонка не ID, объект без номера; чистые хелперы _text/_int/_dup_keys."""
from __future__ import annotations

from app.modules.fund.application import fund_xlsx as fx

from .test_fund_xlsx import book, errs

# ── чистые хелперы ───────────────────────────────────────────────────────────

def test_text_turns_integer_float_into_int_text():
    assert fx._text(3.0) == "3"


def test_int_rejects_out_of_range():
    ctx = fx._Ctx()
    assert fx._int(str(2**31), ctx, "Лист", 1, "ID") is None
    assert fx._int("-1", ctx, "Лист", 2, "ID") is None
    assert len(ctx.errors) == 2
    assert all("вне допустимого диапазона" in e.message for e in ctx.errors)


def test_dup_keys_skips_empty_key():
    ctx = fx._Ctx()
    items = [fx.ParsedFlag(1, None, "", ""), fx.ParsedFlag(2, None, "", "#fff")]
    fx._dup_keys(items, lambda f: f.title, "Флаги", "флаг", ctx)
    assert ctx.errors == []


# ── разбор файла ─────────────────────────────────────────────────────────────

def test_parse_skips_fully_empty_rows_keeping_row_numbers():
    cats = [[None, "AAA", "а", "room", 1, "да", 1],
            [" ", None, None, None, None, None, None],
            [None, "BBB", "б", "room", 1, "нет", 2]]
    parsed, e = fx.parse_fund(book(cats=cats, units=[[None, "101", "AAA", None, "1", None]]))
    assert e == [] and [(c.code, c.row_no) for c in parsed.categories] == [("AAA", 2), ("BBB", 4)]


def test_category_requires_code():
    e = errs(book(cats=[[None, None, "Делюкс", "room", 1, "да", 1]]))
    assert e[("Категории", 2)] == "не указан код категории"


def test_category_requires_title():
    e = errs(book(cats=[[None, "DLX", None, "room", 1, "да", 1]]))
    assert e[("Категории", 2)] == "не указано название категории"


def test_category_weight_not_a_number():
    e = errs(book(cats=[[None, "DLX", "Д", "room", "много", "да", 1]]))
    assert e[("Категории", 2)] == "вес: «много» — не число"


def test_flag_without_title_skipped_and_reported():
    e = errs(book(flg=[[None, None, "#ffffff"], [5, "Курящий", "#112233"]]))
    assert e[("Флаги", 2)] == "не указано название флага"


def test_duplicate_flag_column_reported():
    e = errs(book(units=[[None, "101", "DLX", None, "1", None]], ucols=["Балкон", "Балкон"]))
    assert e[("Объекты", 1)] == "колонка флага «Балкон» повторяется"


def test_units_first_column_must_be_id():
    import io

    from openpyxl import load_workbook

    data = book()
    wb = load_workbook(io.BytesIO(data))
    wb["Объекты"]["A1"] = "номер"
    buf = io.BytesIO()
    wb.save(buf)
    e = errs(buf.getvalue())
    assert e[("Объекты", 1)] == "первая колонка должна быть ID"


def test_parse_wraps_unexpected_structure(monkeypatch):
    """Разбор не бросает исключение наружу: неожиданная структура — ошибка файла."""
    def boom(*a, **k):
        raise RuntimeError("неожиданно")

    monkeypatch.setattr(fx, "_parse", boom)
    parsed, e = fx.parse_fund(book())
    assert parsed is None
    assert e[-1].message == "файл повреждён или имеет неожиданную структуру"


def test_unit_requires_label():
    e = errs(book(units=[[None, None, "DLX", None, "1", None]]))
    assert e[("Объекты", 2)] == "не указан номер объекта"
