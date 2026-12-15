"""Ветви начальной загрузки фонда (fund_reset): план загрузки файла, отпечатки предпросмотра,
имена листов сырой копии, конфликт имени копии. plan_load — чистая функция."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.modules.fund.application.fund import FundConflict, FundError
from app.modules.fund.application.fund_xlsx import (
    ParsedCategory,
    ParsedFlag,
    ParsedFund,
    ParsedGroup,
    ParsedUnit,
)
from app.modules.stays.adapters import backups, replacement
from app.modules.stays.application import fund_reset as fr

KINDS = [SimpleNamespace(id=1, title="Номер", archived=False)]


def _parsed(**over) -> ParsedFund:
    base = ParsedFund(
        categories=[ParsedCategory(row_no=2, id=None, code="TA", title="Кат", kind="Номер",
                                   weight=1.0, escorted=False, sort_order=0)],
        groups=[ParsedGroup(row_no=2, id=None, path=("Корпус",), sort_order=0)],
        flags=[ParsedFlag(row_no=2, id=None, title="Вид на море", color="#112233")],
        units=[ParsedUnit(row_no=2, id=None, label="4003", category_code="TA",
                          group_path=("Корпус",), floor="4", flags=frozenset({"Вид на море"}))])
    for key, value in over.items():
        setattr(base, key, value)
    return base


def _errors(parsed: ParsedFund) -> str:
    plan, errors = fr.plan_load(parsed, KINDS)
    assert errors, f"ожидались ошибки, план: {plan}"
    return "; ".join(f"{e.sheet}:{e.row} {e.message}" for e in errors)


def test_plan_load_valid_file():
    plan, errors = fr.plan_load(_parsed(), KINDS)
    assert errors == []
    assert plan["categories"][0]["kind_id"] == 1
    assert plan["units"] == [{"label": "4003", "category": "TA", "path": ["Корпус"],
                              "floor": "4", "flags": ["Вид на море"]}]


def test_plan_load_category_errors():
    text = _errors(_parsed(categories=[
        ParsedCategory(row_no=2, id=None, code="", title="", kind="Номер", weight=1.0,
                       escorted=False, sort_order=0)]))
    assert "не указан код или название" in text
    text = _errors(_parsed(categories=[
        ParsedCategory(row_no=2, id=None, code="TK", title="Кат", kind="  ", weight=1.0,
                       escorted=False, sort_order=0)]))
    assert "не указан вид категории" in text
    text = _errors(_parsed(categories=[
        ParsedCategory(row_no=2, id=None, code="C" * 17, title="Кат", kind="Номер", weight=1.0,
                       escorted=False, sort_order=0),
        ParsedCategory(row_no=3, id=None, code="C" * 17, title="Т" * 121, kind="Номер", weight=1.0,
                       escorted=False, sort_order=0)]))
    assert "длиннее 16" in text and "повторяется (первый раз в строке 2)" in text
    assert "длиннее 120" in text


def test_plan_load_group_errors():
    text = _errors(_parsed(groups=[
        ParsedGroup(row_no=2, id=None, path=("Корпус/Этаж",), sort_order=0),
        ParsedGroup(row_no=3, id=None, path=("Корпус",), sort_order=0),
        ParsedGroup(row_no=4, id=None, path=("Корпус",), sort_order=0),
        ParsedGroup(row_no=5, id=None, path=("Корпус", "Э" * 121), sort_order=0),
        ParsedGroup(row_no=6, id=None, path=("Нет такого", "Этаж"), sort_order=0)]))
    assert "пустое звено или «/»" in text
    assert "путь «Корпус» повторяется" in text
    assert "название узла длиннее 120" in text
    assert "нет родителя «Нет такого»" in text


def test_plan_load_flag_errors():
    text = _errors(_parsed(flags=[
        ParsedFlag(row_no=2, id=None, title="", color=""),
        ParsedFlag(row_no=3, id=None, title="Ф" * 81, color="яркий"),
        ParsedFlag(row_no=4, id=None, title="Ф" * 81, color="")]))
    assert "длиннее 80" in text and "ожидается #RRGGBB" in text
    assert "повторяется" in text


def test_plan_load_unit_errors():
    text = _errors(_parsed(units=[
        ParsedUnit(row_no=2, id=None, label="", category_code="TA", group_path=None, floor=""),
        ParsedUnit(row_no=3, id=None, label="4" * 41, category_code="TA", group_path=None,
                   floor="1" * 9)]))
    assert "не указан номер объекта" in text
    assert "длиннее 40" in text and "этаж длиннее 8" in text


# ── отпечатки и предпросмотр ─────────────────────────────────────────────────

def test_parse_fingerprint_errors():
    with pytest.raises(FundError, match="Нет отпечатка предпросмотра"):
        fr.parse_fingerprint("не json")
    with pytest.raises(FundError, match="Нет отпечатка предпросмотра"):
        fr.parse_fingerprint("[1, 2]")


def test_task_links_without_provider(monkeypatch):
    monkeypatch.setattr(fr, "_task_links_provider", None)
    with pytest.raises(RuntimeError, match="Чтение связей задач не подключено"):
        fr._task_links(None)


def test_preview_with_bad_file_raises(db):
    with pytest.raises(fr.FundFileError):
        fr.preview(db, _parsed(units=[ParsedUnit(row_no=2, id=None, label="",
                                                 category_code="TA", group_path=None, floor="")]),
                   b"workbook")


# ── копия ────────────────────────────────────────────────────────────────────

def test_raw_sheet_names_deduplicates(monkeypatch):
    # разные таблицы, чьи имена совпадают после обрезки до 31 символа
    fake = (SimpleNamespace(__tablename__="а" * 31 + "_первая"),
            SimpleNamespace(__tablename__="а" * 31 + "_вторая"))
    monkeypatch.setattr(replacement, "WIPE", fake)
    names = replacement.raw_sheet_names()
    assert len(set(names.values())) == 2
    assert all(len(v) <= 31 for v in names.values())


def test_backup_name_conflict(db, tmp_path, monkeypatch, freeze):
    monkeypatch.setattr(backups, "BACKUP_DIR", tmp_path)
    with freeze("2093-01-01 09:00:00"):                     # 12:00:00 по времени объекта (UTC+3)
        (tmp_path / "stays-20930101-120000.xlsx").write_bytes(b"old backup")
        with pytest.raises(FundConflict, match="уже есть — повторите через секунду"):
            fr.backup_module(db)


def test_backup_cleanup_keeps_write_error(db, tmp_path, monkeypatch):
    """Сбой удаления .part не должен скрыть причину отказа в замене фонда."""
    from pathlib import Path

    def no_space(fd):
        raise OSError(28, "Нет места")

    def denied(path, *args, **kwargs):
        assert path.suffix == ".part"
        raise PermissionError("Очистка запрещена")

    monkeypatch.setattr(backups, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(backups.os, "fsync", no_space)
    monkeypatch.setattr(Path, "unlink", denied)
    with pytest.raises(fr.BackupError, match="Нет места") as error:
        fr.backup_module(db)
    assert error.value.__cause__.errno == 28
    assert not list(tmp_path.glob("*.xlsx"))
