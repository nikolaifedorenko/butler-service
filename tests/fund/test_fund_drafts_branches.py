"""Ветви fund_drafts: валидация действий черновика, перенос правок в поздние версии (§4.4),
начальная загрузка и файловый путь. Фикстура world — из test_fund_drafts."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import delete, select, update

from app.modules.fund.adapters.orm import UnitStateFlag
from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.application.catalog import (
    CategoryState,
    FundGroup,
    FundVersion,
    GroupState,
    UnitFlag,
    UnitState,
)
from app.modules.fund.application.fund import FundConflict, FundError, draft_store
from app.modules.fund.application.fund_versions import snapshot_of
from app.modules.fund.application.fund_xlsx import (
    ParsedCategory,
    ParsedFlag,
    ParsedFund,
    ParsedGroup,
    ParsedUnit,
)
from app.modules.fund.ports.drafts import MutableFund
from tests.fund.test_fund_drafts import NOW, V0, D, _open, world  # noqa: F401 — world это фикстура
from tests.stays.helpers import kind_id

D2 = dt.date(2093, 3, 1)


def _publish_later(db, day=D2) -> int:
    """Поздняя опубликованная версия — копия V0 (правится ORM-строками под сценарий)."""
    v = FundVersion(valid_from=day, status="published", rev=1)
    db.add(v)
    db.flush()
    draft_store(db).copy_states(db.scalar(select(FundVersion.id).where(FundVersion.valid_from == V0)), v.id)
    db.flush()
    return v.id


# ── открытие и дата черновика ────────────────────────────────────────────────

def test_open_draft_without_any_version(db, monkeypatch):
    monkeypatch.setattr(db, "scalar", lambda *a, **k: None)
    with pytest.raises(FundError, match="нет ни одной версии"):
        fd.open_draft(draft_store(db), D, None)


def test_move_draft_date_to_published_day(db, world):
    d = _open(db)
    _publish_later(db)
    with pytest.raises(FundConflict, match="на эту дату уже есть версия"):
        fd.move_draft_date(draft_store(db), d.id, d.rev, D2)


# ── валидация полей и ссылок ─────────────────────────────────────────────────

def test_category_field_errors(db, world):
    d = _open(db)
    with pytest.raises(FundError, match="код категории: укажите"):
        fd.save_category(draft_store(db), d.id, d.rev, {"code": "  "}, None)
    with pytest.raises(FundError, match="не длиннее 16"):
        fd.save_category(draft_store(db), d.id, d.rev, {"code": "X" * 17}, None)
    with pytest.raises(FundError, match="вид категории: укажите"):
        fd.save_category(draft_store(db), d.id, d.rev, {"code": "OK", "title": "Т", "kind_id": None}, None)
    with pytest.raises(FundError, match="вес категории — число"):
        fd.save_category(draft_store(db), d.id, d.rev, {"code": "OK", "title": "Т", "kind_id": kind_id("room"),
                                           "weight": "много"}, None)
    with pytest.raises(FundError, match="больше нуля"):
        fd.save_category(draft_store(db), d.id, d.rev, {"code": "OK", "title": "Т", "kind_id": kind_id("room"),
                                           "weight": 0}, None)


def test_unknown_refs_in_units(db, world):
    d = _open(db)
    with pytest.raises(FundError, match="категории нет в черновике"):
        fd.save_unit(draft_store(db), d.id, d.rev, {"label": "Н1", "category_id": 10 ** 9}, None)
    with pytest.raises(FundError, match="узла дерева нет в черновике"):
        fd.save_unit(draft_store(db), d.id, d.rev, {"label": "Н1", "category_id": world["a"],
                                       "group_id": 10 ** 9}, None)
    with pytest.raises(FundError, match="объекта нет в черновике"):
        fd.retire_unit(draft_store(db), d.id, d.rev, 10 ** 9)


def test_unit_flags_unknown_and_removal(db, world):
    d = _open(db)
    with pytest.raises(FundError, match="нет в справочнике"):
        fd.save_unit(draft_store(db), d.id, d.rev, {"flags": [10 ** 9]}, world["u1"])
    fd.save_unit(draft_store(db), d.id, d.rev, {"flags": []}, world["u1"])       # снять все флаги
    assert snapshot_of(db, d.id).units[world["u1"]].flags == frozenset()


def test_unit_label_taken(db, world):
    d = _open(db)
    with pytest.raises(FundConflict, match="уже занято"):
        fd.save_unit(draft_store(db), d.id, d.rev, {"label": "4003"}, world["u2"])


def test_retire_group_with_subgroups(db, world):
    d = _open(db)
    parent = fd.save_group(draft_store(db), d.id, d.rev, {"title": "Родитель"}, None)
    fd.save_group(draft_store(db), d.id, d.rev, {"title": "Ребёнок", "parent_id": parent}, None)
    with pytest.raises(FundConflict, match="есть подузлы"):
        fd.retire_group(draft_store(db), d.id, d.rev, parent)


def test_split_needs_two_parts(db, world):
    d = _open(db)
    with pytest.raises(FundError, match="минимум две части"):
        fd.split_unit(draft_store(db), d.id, d.rev, world["u1"], [{"label": "одна"}])


def test_set_flag_unknown_flag(db, world):
    d = _open(db)
    with pytest.raises(FundError, match="флага нет в справочнике"):
        fd.set_flag(draft_store(db), d.id, d.rev, 10 ** 9, [world["u1"]], True)
    fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [world["u2"]], False)   # снять флаг, которого нет


def test_store_fund_with_empty_kinds(db, world):
    d = _open(db)
    draft_store(db).store_fund(d.id, MutableFund({"category": {}, "group": {}, "unit": {}}, {}))
    assert snapshot_of(db, d.id).units == {}
    db.rollback()


def test_diff_empty(db, world):
    assert fd.diff(draft_store(db), world["v0"], world["v0"]).empty() is True


# ── перенос в поздние версии (§4.4) ──────────────────────────────────────────

def test_propagate_keeps_field_of_entity_absent_in_later(db, world):
    """Черновик меняет категорию, которой в поздней версии уже нет, — правка остаётся у черновика."""
    d = _open(db)
    fd.save_category(draft_store(db), d.id, d.rev, {"title": "Кат Б новая"}, world["b"])
    later = _publish_later(db)
    db.execute(delete(UnitState).where(UnitState.version_id == later, UnitState.unit_id == world["u2"]))
    db.execute(delete(CategoryState).where(CategoryState.version_id == later,
                                           CategoryState.category_id == world["b"]))
    db.commit()
    out = fd.publish_data(draft_store(db), d.id, d.rev)
    assert any(r["entity"] == "category" and r["id"] == world["b"]
               and r["reason"] == "в этой версии этого нет" for r in out.kept)


def test_propagate_skips_conflicting_label(db, world):
    """Черновик переименовывает объект в обозначение, которое поздняя версия уже заняла, — пропуск."""
    d = _open(db)
    fd.save_unit(draft_store(db), d.id, d.rev, {"label": "Х-1"}, world["u1"])
    later = _publish_later(db)
    db.execute(update(UnitState).where(UnitState.version_id == later,
                                       UnitState.unit_id == world["u2"]).values(label="Х-1"))
    db.commit()
    out = fd.publish_data(draft_store(db), d.id, d.rev)
    assert any(r["entity"] == "unit" and r["id"] == world["u1"] and "уже занято" in r["reason"]
               for r in out.skipped)


def test_propagate_keeps_flags_of_unit_absent_in_later(db, world):
    d = _open(db)
    fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [world["u1"]], False)
    later = _publish_later(db)
    db.execute(delete(UnitState).where(UnitState.version_id == later, UnitState.unit_id == world["u1"]))
    db.commit()
    out = fd.publish_data(draft_store(db), d.id, d.rev)
    assert any(r["entity"] == "unit" and r["id"] == world["u1"] and r["field"] == "flags"
               and r["reason"] == "в этой версии этого нет" for r in out.kept)


def test_propagate_retire_skipped_when_later_changed_entity(db, world):
    """Черновик выводит категорию Б и её объект; поздняя версия сама меняла объект — и объект,
    и категория остаются (категория занята объектом)."""
    d = _open(db)
    fd.retire_unit(draft_store(db), d.id, d.rev, world["u2"])
    fd.retire_category(draft_store(db), d.id, d.rev, world["b"])
    later = _publish_later(db)
    db.execute(update(UnitState).where(UnitState.version_id == later,
                                       UnitState.unit_id == world["u2"]).values(label="4004-Л"))
    db.commit()
    out = fd.publish_data(draft_store(db), d.id, d.rev)
    assert any(r["entity"] == "unit" and r["id"] == world["u2"] and r["reason"] == "версия меняла его сама"
               for r in out.kept)
    assert any(r["entity"] == "category" and r["id"] == world["b"]
               and "есть объекты" in r["reason"] for r in out.skipped)


def test_propagate_flag_flip_already_matching_in_later(db, world):
    """Поздняя версия уже сама сняла тот же флаг — переносить нечего."""
    d = _open(db)
    fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [world["u1"]], False)
    later = _publish_later(db)
    db.execute(delete(UnitStateFlag).where(UnitStateFlag.version_id == later,
                                              UnitStateFlag.unit_id == world["u1"]))
    db.commit()
    out = fd.publish_data(draft_store(db), d.id, d.rev)
    assert not [r for r in out.propagated if r["field"] == "flags"]


def test_propagate_retires_unit_and_category_in_untouched_later(db, world):
    """Поздняя версия не трогала выведенные черновиком объект и категорию — оба выводятся."""
    d = _open(db)
    fd.retire_unit(draft_store(db), d.id, d.rev, world["u2"])
    fd.retire_category(draft_store(db), d.id, d.rev, world["b"])
    _publish_later(db)
    db.commit()
    out = fd.publish_data(draft_store(db), d.id, d.rev)
    retired = {(r["entity"], r["id"]) for r in out.propagated if r["action"] == "retired"}
    assert ("unit", world["u2"]) in retired and ("category", world["b"]) in retired


def test_propagate_group_cycle_skipped(db, world):
    """Поздняя версия сама перестроила дерево так, что перенос родителя из черновика дал бы цикл."""
    d = _open(db)
    fd.save_group(draft_store(db), d.id, d.rev, {"title": "Этаж", "parent_id": None}, world["g2"])
    fd.save_group(draft_store(db), d.id, d.rev, {"title": "Корпус", "parent_id": world["g2"]}, world["g1"])
    later = _publish_later(db)
    g4 = FundGroup()
    db.add(g4)
    db.flush()
    db.add(GroupState(version_id=later, group_id=g4.id, parent_id=world["g1"], title="Поздний"))
    db.flush()
    db.execute(update(GroupState).where(GroupState.version_id == later,
                                        GroupState.group_id == world["g2"]).values(parent_id=g4.id))
    db.commit()
    out = fd.publish_data(draft_store(db), d.id, d.rev)
    assert any(r["entity"] == "group" and r["id"] == world["g1"] and "потомке" in r["reason"]
               for r in out.skipped)


# ── конфликты и занятость снимка напрямую ────────────────────────────────────

def _fund() -> MutableFund:
    return MutableFund(
        {"category": {1: {"code": "A", "title": "А", "kind_id": 1, "weight": 1, "escorted": False,
                          "sort_order": 0}},
         "group": {10: {"parent_id": None, "title": "К", "sort_order": 0, "escorted": False},
                   11: {"parent_id": 10, "title": "Э", "sort_order": 0, "escorted": False},
                   12: {"parent_id": None, "title": "Пустой", "sort_order": 0, "escorted": False}},
         "unit": {100: {"label": "4003", "category_id": 1, "group_id": 11, "floor": ""}}},
        {100: set()})


def test_conflicts_of_snapshot_rows():
    f = _fund()
    assert "категории объекта" in fd._conflict(f, "unit", 2, {"label": "Н", "category_id": 99, "group_id": None})
    assert "узла объекта" in fd._conflict(f, "unit", 2, {"label": "Н", "category_id": 1, "group_id": 99})
    assert "уже занято" in fd._conflict(f, "unit", 2, {"label": "4003", "category_id": 1, "group_id": None})
    assert "код категории" in fd._conflict(f, "category", 2, {"code": "A"})
    assert "родительского узла" in fd._conflict(f, "group", 12, {"parent_id": 99})
    assert "в своём потомке" in fd._conflict(f, "group", 10, {"parent_id": 11})
    assert fd._conflict(f, "unit", 100, {"label": "4003", "category_id": 1, "group_id": 11}) is None


def test_busy_entities_of_snapshot():
    f = _fund()
    assert fd._busy(f, "category", 1) == "в категории этой версии есть объекты"
    assert fd._busy(f, "group", 11) == "в узле этой версии есть объекты"
    assert fd._busy(f, "group", 10) == "в узле этой версии есть подузлы"
    assert fd._busy(f, "group", 12) is None
    assert fd._busy(f, "category", 99) is None


# ── начальная загрузка ───────────────────────────────────────────────────────

def test_seed_initial_requires_initial_version(db, monkeypatch):
    monkeypatch.setattr(db, "scalar", lambda *a, **k: None)
    with pytest.raises(FundError, match="исходной версии фонда нет"):
        fd.seed_initial(draft_store(db), [], [], [], [])


def test_seed_initial_rejects_slash_in_group_title(db, world):
    vid = db.scalar(select(FundVersion.id).where(FundVersion.valid_from == fd.INITIAL_DATE,
                                                 FundVersion.status == "published"))
    db.execute(delete(UnitState).where(UnitState.version_id == vid))     # в своей транзакции, откат вернёт
    db.flush()
    try:
        with pytest.raises(FundError, match="нельзя использовать «/»"):
            fd.seed_initial(draft_store(db), [], [{"path": ("Корпус/Этаж",)}], [], [])
    finally:
        db.rollback()


def test_seed_initial_reuses_existing_flag_title(db, world):
    vid = db.scalar(select(FundVersion.id).where(FundVersion.valid_from == fd.INITIAL_DATE,
                                                 FundVersion.status == "published"))
    existing = db.scalar(select(UnitFlag.title))
    db.execute(delete(UnitStateFlag).where(UnitStateFlag.version_id == vid))
    db.execute(delete(UnitState).where(UnitState.version_id == vid))
    db.flush()
    try:
        fd.seed_initial(draft_store(db), [], [], [{"title": existing, "color": "#112233"}], [])
        assert db.scalar(select(UnitFlag.id).where(UnitFlag.title == existing,
                                                   UnitFlag.color == "#112233")) is None
    finally:
        db.rollback()


# ── файловый путь ────────────────────────────────────────────────────────────

def _parsed(**over) -> ParsedFund:
    """Файл, повторяющий мир фикстуры, с точечными правками."""
    base = ParsedFund(
        categories=[ParsedCategory(row_no=2, id=None, code="TA", title="Кат А", kind="номер",
                                   weight=1.0, escorted=False, sort_order=0),
                    ParsedCategory(row_no=3, id=None, code="TB", title="Кат Б", kind="номер",
                                   weight=1.0, escorted=False, sort_order=10)],
        groups=[ParsedGroup(row_no=2, id=None, path=("Корпус",), sort_order=0),
                ParsedGroup(row_no=3, id=None, path=("Корпус", "Этаж"), sort_order=10)],
        flags=[],
        units=[ParsedUnit(row_no=2, id=None, label="4003", category_code="TA",
                          group_path=("Корпус", "Этаж"), floor="4"),
               ParsedUnit(row_no=3, id=None, label="4004", category_code="TB",
                          group_path=("Корпус",), floor="4")])
    for key, value in over.items():
        setattr(base, key, value)
    return base


def _with_ids(parsed: ParsedFund, world) -> ParsedFund:
    parsed.categories[0].id, parsed.categories[1].id = world["a"], world["b"]
    parsed.groups[0].id, parsed.groups[1].id = world["g1"], world["g2"]
    parsed.units[0].id, parsed.units[1].id = world["u1"], world["u2"]
    return parsed


def test_file_validation_errors(db, world):
    d = _open(db)
    db.commit()          # ошибки файла пишут до первой записи; черновик должен пережить кейсы
    kind = {"kind": "номер"}
    cases = [
        ("длиннее 16", {"categories": [
            ParsedCategory(row_no=2, id=world["a"], code="C" * 17, title="Кат А", weight=1.0,
                           escorted=False, sort_order=0, **kind)]}),
        ("длиннее 120", {"categories": [
            ParsedCategory(row_no=2, id=world["a"], code="TA", title="Т" * 121, weight=1.0,
                           escorted=False, sort_order=0, **kind)]}),
        ("ожидается число больше 0", {"categories": [
            ParsedCategory(row_no=2, id=world["a"], code="TA", title="Кат А", weight=-1,
                           escorted=False, sort_order=0, **kind)]}),
        ("название узла длиннее 120", {"groups": [
            ParsedGroup(row_no=2, id=world["g1"], path=("К" * 121,), sort_order=0)]}),
        ("номер объекта длиннее 40", {"units": [
            ParsedUnit(row_no=2, id=world["u1"], label="4" * 41, category_code="TA",
                       group_path=None, floor="")]}),
        ("этаж длиннее 8", {"units": [
            ParsedUnit(row_no=2, id=world["u1"], label="4003", category_code="TA",
                       group_path=None, floor="1" * 9)]}),
        ("«Из чего»: ID", {"units": [
            ParsedUnit(row_no=2, id=None, label="Новый", category_code="TA",
                       group_path=None, floor="", predecessors=[10 ** 9])]}),
        ("длиннее 80 символов", {"flags": [
            ParsedFlag(row_no=0, id=None, title="Ф" * 81, color="")]}),
    ]
    for text, patch in cases:
        parsed = _with_ids(_parsed(), world)
        for key, value in patch.items():        # строки патча уже несут нужные id
            setattr(parsed, key, value)
        with pytest.raises(fd.FundFileError, match=text):
            fd.apply_file(draft_store(db), d.id, d.rev, parsed)


def test_file_keeps_kind_of_existing_category(db, world):
    d = _open(db)
    parsed = _with_ids(_parsed(), world)
    parsed.categories[0].kind = ""                                  # пусто — вид не меняется
    fd.apply_file(draft_store(db), d.id, d.rev, parsed)
    assert snapshot_of(db, d.id).categories[world["a"]].kind_id == kind_id("room")


def test_file_new_flag_with_color_and_recolour_by_column(db, world):
    d = _open(db)
    existing = db.get(UnitFlag, world["flag"])
    old_color = existing.color or "#3b6fd8"
    parsed = _with_ids(_parsed(), world)
    parsed.flags = [ParsedFlag(row_no=2, id=None, title="Флаг из файла", color="#123456"),
                    ParsedFlag(row_no=0, id=None, title=existing.title, color="#654321")]
    parsed.flag_columns = ["Флаг из файла", existing.title]
    parsed.units[0].flags = frozenset({"Флаг из файла", existing.title})
    parsed.units[1].flags = frozenset({existing.title})
    _, changes = fd.apply_file(draft_store(db), d.id, d.rev, parsed)
    assert changes["created"] == [{"id": changes["created"][0]["id"], "title": "Флаг из файла"}]
    assert changes["recoloured"] == [{"id": world["flag"], "from": old_color, "to": "#654321"}]
    assert db.get(UnitFlag, world["flag"]).color == "#654321"


def test_file_weight_rejects_non_finite():
    assert fd._file_weight(float("inf")) is None
    assert fd._file_weight(1.5) is not None


def test_flag_dictionary_unknown_ids(db, world):
    with pytest.raises(FundError, match="флага нет в справочнике"):
        fd.save_flag(draft_store(db), {"title": "Новый"}, 10 ** 9)
    with pytest.raises(FundError, match="флага нет в справочнике"):
        fd.archive_flag(draft_store(db), 10 ** 9, True)
