"""fund_drafts: черновик фонда, действия и публикация (спецификация stays-fund-versions §4)."""
from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import delete, func, select

from app.core.audit import AuditLog
from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.application.fund import FundConflict, FundError, draft_store
from app.modules.fund.application.fund_versions import fund_on, snapshot_of
from app.modules.fund.models import (
    Category,
    CategoryState,
    FundGroup,
    FundVersion,
    GroupState,
    Unit,
    UnitFlag,
    UnitLineage,
    UnitState,
    UnitStateFlag,
)
from app.modules.stays.application import fund_publish as fp
from tests.stays.helpers import kind_id

V0 = dt.date(2093, 1, 1)          # опубликованная версия-основа
NOW = "2093-01-10"
D = dt.date(2093, 2, 1)           # дата черновика в тестах
LO, HI = dt.date(2093, 1, 1), dt.date(2095, 1, 1)


@pytest.fixture()
def world(db, today):
    """Основа V0: категории A и B, узлы Корпус → Этаж, объекты 4003 (A, Этаж, флаг) и 4004 (B)."""
    today(NOW)
    max_unit = db.scalar(select(func.coalesce(func.max(Unit.id), 0)))
    max_cat = db.scalar(select(func.coalesce(func.max(Category.id), 0)))
    max_grp = db.scalar(select(func.coalesce(func.max(FundGroup.id), 0)))
    flag = UnitFlag(title=f"тест-флаг-{max_unit}")
    a, b, g1, g2, u1, u2 = Category(), Category(), FundGroup(), FundGroup(), Unit(), Unit()
    db.add_all([flag, a, b, g1, g2, u1, u2])
    db.flush()
    v = FundVersion(valid_from=V0, status="published", rev=1)
    db.add(v)
    db.flush()
    db.add_all([CategoryState(version_id=v.id, category_id=a.id, code="TA", title="Кат А", kind_id=kind_id("room")),
                CategoryState(version_id=v.id, category_id=b.id, code="TB", title="Кат Б", kind_id=kind_id("room"))])
    db.add(GroupState(version_id=v.id, group_id=g1.id, parent_id=None, title="Корпус"))
    db.flush()
    db.add(GroupState(version_id=v.id, group_id=g2.id, parent_id=g1.id, title="Этаж"))
    db.flush()
    db.add_all([UnitState(version_id=v.id, unit_id=u1.id, label="4003", category_id=a.id, group_id=g2.id, floor="4"),
                UnitState(version_id=v.id, unit_id=u2.id, label="4004", category_id=b.id, group_id=g1.id, floor="4")])
    db.flush()
    db.add(UnitStateFlag(version_id=v.id, unit_id=u1.id, flag_id=flag.id))
    db.commit()
    yield {"v0": v.id, "a": a.id, "b": b.id, "g1": g1.id, "g2": g2.id, "u1": u1.id, "u2": u2.id, "flag": flag.id}
    db.rollback()
    ids = list(db.scalars(select(FundVersion.id).where(FundVersion.valid_from >= LO, FundVersion.valid_from < HI)))
    db.execute(update_null_base(ids))
    db.execute(delete(UnitLineage).where(UnitLineage.version_id.in_(ids)))
    for model in (UnitStateFlag, UnitState, GroupState, CategoryState):
        db.execute(delete(model).where(model.version_id.in_(ids)))
    db.execute(delete(FundVersion).where(FundVersion.id.in_(ids)))
    db.execute(delete(UnitFlag).where(UnitFlag.title.like("тест-флаг-%")))
    db.execute(delete(Unit).where(Unit.id > max_unit))
    db.execute(delete(Category).where(Category.id > max_cat))
    db.execute(delete(FundGroup).where(FundGroup.id > max_grp))
    db.execute(delete(AuditLog).where(AuditLog.action == "stays_fund_version", AuditLog.actor_name == "system"))
    db.commit()


def update_null_base(ids):
    from sqlalchemy import update
    return update(FundVersion).where(FundVersion.base_version_id.in_(ids)).values(base_version_id=None)


def _open(db, day=D):
    return fd.open_draft(draft_store(db), day, None)


def _exact(exc, cls):
    return type(exc.value) is cls


def test_open_draft_in_past_422(db, world):
    with pytest.raises(FundError) as e:
        _open(db, dt.date(2093, 1, 9))
    assert _exact(e, FundError)


def test_second_draft_409(db, world):
    _open(db)
    with pytest.raises(FundConflict):
        _open(db, dt.date(2093, 3, 1))


def test_rev_mismatch_409(db, world):
    d = _open(db)
    fd.save_unit(draft_store(db), d.id, d.rev, {"floor": "5"}, world["u1"])
    with pytest.raises(FundConflict):
        fd.save_unit(draft_store(db), d.id, d.rev - 1, {"floor": "6"}, world["u1"])      # устаревший rev
    assert d.rev == 2


def test_change_category_of_unit_keeps_id(db, world):
    d = _open(db)
    uid = fd.save_unit(draft_store(db), d.id, d.rev, {"category_id": world["b"]}, world["u1"])
    assert uid == world["u1"]
    assert snapshot_of(db, d.id).units[uid].category_id == world["b"]
    assert snapshot_of(db, world["v0"]).units[uid].category_id == world["a"]


def test_rename_category_code_keeps_id(db, world):
    d = _open(db)
    cid = fd.save_category(draft_store(db), d.id, d.rev, {"code": "DKG"}, world["a"])
    assert cid == world["a"]
    assert snapshot_of(db, d.id).categories[cid].code == "DKG"
    assert snapshot_of(db, d.id).categories[cid].title == "Кат А"
    with pytest.raises(FundConflict):                      # код занят другой категорией
        fd.save_category(draft_store(db), d.id, d.rev, {"code": "TB"}, world["a"])


def test_change_label_from_date(db, world):
    d = _open(db)
    fd.save_unit(draft_store(db), d.id, d.rev, {"label": "4103"}, world["u1"])
    fp.publish(db, None, d.id, d.rev)
    u = world["u1"]
    assert fund_on(db, D - dt.timedelta(days=1)).units[u].label == "4003"
    assert fund_on(db, D).units[u].label == "4103"


def test_split_creates_lineage(db, world):
    d = _open(db)
    ids = fd.split_unit(draft_store(db), d.id, d.rev, world["u1"], [{"label": "4003A"}, {"label": "4003B", "floor": "5"}])
    snap = snapshot_of(db, d.id)
    assert world["u1"] not in snap.units
    assert [snap.units[i].label for i in ids] == ["4003A", "4003B"]
    assert snap.units[ids[0]].group_id == world["g2"] and snap.units[ids[0]].floor == "4"
    assert snap.units[ids[0]].flags == {world["flag"]} and snap.units[ids[1]].floor == "5"
    pairs = set(db.execute(select(UnitLineage.unit_id, UnitLineage.predecessor_id)
                           .where(UnitLineage.version_id == d.id)).all())
    assert pairs == {(i, world["u1"]) for i in ids}


def test_merge_mixed_groups_requires_choice(db, world):
    d = _open(db)
    with pytest.raises(FundError):                         # разные узлы и категории, выбора нет
        fd.merge_units(draft_store(db), d.id, d.rev, [world["u1"], world["u2"]], {"label": "4003-4"})
    with pytest.raises(FundError):                         # узел выбран, категория — нет
        fd.merge_units(draft_store(db), d.id, d.rev, [world["u1"], world["u2"]], {"label": "M", "group_id": world["g1"]})
    new = fd.merge_units(draft_store(db), d.id, d.rev, [world["u1"], world["u2"]],
                         {"label": "4003-4", "group_id": world["g1"], "category_id": world["a"]})
    snap = snapshot_of(db, d.id)
    assert set(snap.units) == {new} and snap.units[new].flags == {world["flag"]}
    assert set(db.scalars(select(UnitLineage.predecessor_id).where(UnitLineage.unit_id == new))) \
        == {world["u1"], world["u2"]}


def test_retire_category_with_units_409(db, world):
    d = _open(db)
    with pytest.raises(FundConflict):
        fd.retire_category(draft_store(db), d.id, d.rev, world["a"])
    fd.retire_unit(draft_store(db), d.id, d.rev, world["u1"])
    fd.retire_category(draft_store(db), d.id, d.rev, world["a"])
    assert world["a"] not in snapshot_of(db, d.id).categories


def test_retire_group_with_units_or_children_409(db, world):
    d = _open(db)
    with pytest.raises(FundConflict):
        fd.retire_group(draft_store(db), d.id, d.rev, world["g1"])            # подузел и объект
    with pytest.raises(FundConflict):
        fd.retire_group(draft_store(db), d.id, d.rev, world["g2"])            # объект
    fd.retire_unit(draft_store(db), d.id, d.rev, world["u1"])
    fd.retire_group(draft_store(db), d.id, d.rev, world["g2"])
    assert world["g2"] not in snapshot_of(db, d.id).groups


def test_group_cycle_422(db, world):
    d = _open(db)
    for gid, parent in ((world["g1"], world["g2"]), (world["g1"], world["g1"])):
        with pytest.raises(FundError) as e:
            fd.save_group(draft_store(db), d.id, d.rev, {"parent_id": parent}, gid)
        assert _exact(e, FundError)
    new = fd.save_group(draft_store(db), d.id, d.rev, {"title": "Новый", "parent_id": world["g2"]}, None)
    assert snapshot_of(db, d.id).groups[new].path == (world["g1"], world["g2"], new)


def test_flag_from_date(db, world):
    d = _open(db)
    fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [world["u2"]], True)
    fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [world["u1"]], False)
    fp.publish(db, None, d.id, d.rev)
    before, after = fund_on(db, D - dt.timedelta(days=1)), fund_on(db, D)
    assert before.units[world["u1"]].flags == {world["flag"]} and before.units[world["u2"]].flags == set()
    assert after.units[world["u1"]].flags == set() and after.units[world["u2"]].flags == {world["flag"]}


def test_draft_on_existing_version_date_replaces_it(db, world):
    d = _open(db)
    fd.save_unit(draft_store(db), d.id, d.rev, {"floor": "7"}, world["u1"])
    first = fp.publish(db, None, d.id, d.rev).version
    d2 = _open(db, D)                                     # правка «с той же даты»
    assert d2.valid_from == D and d2.base_version_id == first.id
    assert snapshot_of(db, d2.id).units[world["u1"]].floor == "7"
    fd.save_unit(draft_store(db), d2.id, d2.rev, {"floor": "8", "label": "4003x"}, world["u1"])
    second = fp.publish(db, None, d2.id, d2.rev).version
    assert second.id == first.id and fd.current_draft(draft_store(db)) is None
    assert db.scalar(select(func.count()).select_from(FundVersion).where(FundVersion.valid_from == D)) == 1
    u = fund_on(db, D).units[world["u1"]]
    assert (u.floor, u.label) == ("8", "4003x")
    assert fund_on(db, D - dt.timedelta(days=1)).units[world["u1"]].floor == "4"


def test_publish_stale_draft_date_409(db, world, today):
    d = _open(db, dt.date(2093, 1, 11))                   # «завтра»
    today("2093-01-12")                                   # «сегодня» — послезавтра
    with pytest.raises(FundConflict, match="сдвиньте"):
        fp.publish(db, None, d.id, d.rev)
    fd.move_draft_date(draft_store(db), d.id, d.rev, dt.date(2093, 1, 12))
    assert fp.publish(db, None, d.id, d.rev).version.valid_from == dt.date(2093, 1, 12)


def test_publish_writes_audit(db, world):
    d = _open(db)
    fd.save_unit(draft_store(db), d.id, d.rev, {"label": "4103"}, world["u1"])
    v = fp.publish(db, None, d.id, d.rev).version
    db.flush()
    row = db.scalar(select(AuditLog).where(AuditLog.action == "stays_fund_version").order_by(AuditLog.id.desc()))
    assert row.target == f"fund_version:{v.id}" and "4103" in json.dumps(row.payload, ensure_ascii=False)


def test_diff_kinds(db, world):
    d = _open(db)
    fd.save_unit(draft_store(db), d.id, d.rev, {"label": "4103"}, world["u1"])
    fd.retire_unit(draft_store(db), d.id, d.rev, world["u2"])
    new = fd.save_unit(draft_store(db), d.id, d.rev, {"label": "9", "category_id": world["a"]}, None)
    fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [new], True)
    out = fd.diff(draft_store(db), world["v0"], d.id)
    kinds = {e["id"]: e["kind"] for e in out.units}
    assert kinds == {world["u1"]: "changed", world["u2"]: "retired", new: "added"}
    assert out.categories == [] and out.groups == [] and out.flags == []


def test_delete_current_version_409(db, world):
    with pytest.raises(FundConflict):
        fp.delete_version(db, world["v0"])                # действующая
    first = db.scalar(select(FundVersion.id).order_by(FundVersion.valid_from).limit(1))
    with pytest.raises(FundConflict):
        fp.delete_version(db, first)                      # исходная


def test_delete_future_version_ok(db, world):
    d = _open(db)
    v = fp.publish(db, None, d.id, d.rev).version
    fp.delete_version(db, v.id)
    assert db.get(FundVersion, v.id) is None
    d2 = _open(db, dt.date(2093, 3, 1))                   # черновик тоже удаляется
    fp.delete_version(db, d2.id, expected_draft_rev=d2.rev)
    assert fd.current_draft(draft_store(db)) is None
    assert d.id  # публикация переиспользовала строку черновика


def test_delete_used_flag_409_archive_ok(db, world):
    with pytest.raises(FundConflict):
        fd.delete_flag(draft_store(db), world["flag"])
    fd.archive_flag(draft_store(db), world["flag"], True)
    assert db.get(UnitFlag, world["flag"]).archived is True
    d = _open(db)
    with pytest.raises(FundError):                        # архивный флаг не ставится
        fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [world["u2"]], True)
    free = fd.save_flag(draft_store(db), {"title": "тест-флаг-свободный"}, None)
    fd.delete_flag(draft_store(db), free)
    assert db.get(UnitFlag, free) is None


def test_delete_version_under_draft_409(db, world):
    d = _open(db)
    v = fp.publish(db, None, d.id, d.rev).version
    d2 = _open(db, D)                                     # черновик опирается на v
    assert d2.base_version_id == v.id
    with pytest.raises(FundConflict, match="черновик"):
        fp.delete_version(db, v.id)
    fp.delete_version(db, d2.id, expected_draft_rev=d2.rev)
    fp.delete_version(db, v.id)
    assert d.id


def test_split_and_merge_keep_archived_flag(db, world):
    fd.archive_flag(draft_store(db), world["flag"], True)
    d = _open(db)
    a, b = fd.split_unit(draft_store(db), d.id, d.rev, world["u1"], [{"label": "S1"}, {"label": "S2"}])
    assert snapshot_of(db, d.id).units[a].flags == {world["flag"]}
    m = fd.merge_units(draft_store(db), d.id, d.rev, [a, b], {"label": "M1"})
    assert snapshot_of(db, d.id).units[m].flags == {world["flag"]}
    with pytest.raises(FundError):                        # а вот выбрать архивный флаг заново нельзя
        fd.save_unit(draft_store(db), d.id, d.rev, {"label": "N", "category_id": world["a"], "flags": [world["flag"]]}, None)


def test_publish_checks_rev_under_lock(db, world):
    d = _open(db)
    fd.save_unit(draft_store(db), d.id, d.rev, {"floor": "5"}, world["u1"])
    with pytest.raises(FundConflict):
        fp.publish(db, None, d.id, d.rev - 1)
    assert fd.current_draft(draft_store(db)) is not None
    fp.publish(db, None, d.id, d.rev)
    assert fd.current_draft(draft_store(db)) is None


def test_group_title_with_slash_422(db, world):
    d = _open(db)
    with pytest.raises(FundError) as e:
        fd.save_group(draft_store(db), d.id, d.rev, {"title": "A/B", "parent_id": world["g1"]}, None)
    assert _exact(e, FundError) and "«/»" in str(e.value)
    with pytest.raises(FundError):
        fd.seed_initial(draft_store(db), [], [{"path": ["A/B"]}], [], [])


def test_sibling_group_with_same_title_409(db, world):
    d = _open(db)
    fd.save_group(draft_store(db), d.id, d.rev, {"title": "Дубль", "parent_id": world["g1"]}, None)
    d = fd.current_draft(draft_store(db))
    with pytest.raises(FundConflict):
        fd.save_group(draft_store(db), d.id, d.rev, {"title": "Дубль", "parent_id": world["g1"]}, None)
    fd.save_group(draft_store(db), d.id, d.rev, {"title": "Дубль", "parent_id": world["g2"]}, None)   # другой родитель — можно


def test_missing_draft_409(db, world):
    """Нет черновика — состояние, а не ввод: 409 (FundConflict) и у записи, и у публикации."""
    with pytest.raises(FundConflict):
        fd.save_unit(draft_store(db), 999999, 1, {"floor": "5"}, world["u1"])
    with pytest.raises(FundConflict):
        fp.publish(db, None, 999999, 1)


def test_repeated_ids_in_merge_and_set_flag(db, world):
    """Повтор id в объединении и флаге — как один id, без IntegrityError."""
    d = _open(db)
    fd.set_flag(draft_store(db), d.id, d.rev, world["flag"], [world["u2"], world["u2"]], True)
    new = fd.merge_units(draft_store(db), d.id, d.rev, [world["u1"], world["u1"], world["u2"]],
                         {"label": "M", "group_id": world["g1"], "category_id": world["a"]})
    preds = set(db.scalars(select(UnitLineage.predecessor_id).where(UnitLineage.unit_id == new)))
    assert preds == {world["u1"], world["u2"]}
    with pytest.raises(FundError) as e:
        fd.merge_units(draft_store(db), d.id, d.rev, [world["u1"], world["u1"]], {"label": "N"})      # один объект дважды
    assert _exact(e, FundError)


@pytest.mark.parametrize("bad", ["abc", None, 1.5, True, 10**9])
def test_bad_sort_order_422(db, world, bad):
    d = _open(db)
    for call in (lambda: fd.save_category(draft_store(db), d.id, d.rev, {"sort_order": bad}, world["a"]),
                 lambda: fd.save_group(draft_store(db), d.id, d.rev, {"sort_order": bad}, world["g1"]),
                 lambda: fd.save_flag(draft_store(db), {"sort_order": bad}, world["flag"])):
        with pytest.raises(FundError) as e:
            call()
        assert _exact(e, FundError)


def test_fund_on_before_first_version(db, world):
    with pytest.raises(LookupError, match="дата раньше начала фонда"):     # не IndexError пустой ленты
        fund_on(db, dt.date(1999, 12, 31))


def test_group_escorted_versioned(db, world):
    d = _open(db)
    fd.save_group(draft_store(db), d.id, d.rev, {"escorted": True}, world["g1"])
    fp.publish(db, None, d.id, d.rev)
    assert fund_on(db, D - dt.timedelta(days=1)).groups[world["g1"]].escorted is False
    assert fund_on(db, D).groups[world["g1"]].escorted is True
    assert fund_on(db, D).groups[world["g2"]].escorted is False       # узел отмечается сам, не потомки


def test_branch_inherits_escorted(db, world):
    d = _open(db)
    fd.save_group(draft_store(db), d.id, d.rev, {"escorted": True}, world["g1"])
    fp.publish(db, None, d.id, d.rev)
    snap, before = fund_on(db, D), fund_on(db, D - dt.timedelta(days=1))
    assert snap.unit_escorted(world["u1"]) and snap.unit_escorted(world["u2"])   # u1 — во внуке, u2 — в самом узле
    assert not before.unit_escorted(world["u1"]) and not snap.unit_escorted(None) and not snap.unit_escorted(-1)


def test_unit_escorted_by_category(db, world):
    d = _open(db)
    fd.save_category(draft_store(db), d.id, d.rev, {"escorted": True}, world["b"])
    fp.publish(db, None, d.id, d.rev)
    snap = fund_on(db, D)
    assert snap.unit_escorted(world["u2"]) and not snap.unit_escorted(world["u1"])


def test_group_escorted_in_diff(db, world):
    d = _open(db)
    fd.save_group(draft_store(db), d.id, d.rev, {"escorted": True}, world["g2"])
    out = fd.diff(draft_store(db), world["v0"], d.id)
    (entry,) = out.groups
    assert entry["id"] == world["g2"] and entry["kind"] == "changed"
    assert entry["before"]["escorted"] is False and entry["after"]["escorted"] is True


def test_carry_to_later_versions_keeps_escorted(db, world):
    later = fd.open_draft(draft_store(db), dt.date(2093, 3, 1), None)
    fd.save_unit(draft_store(db), later.id, later.rev, {"floor": "9"}, world["u1"])
    fp.publish(db, None, later.id, later.rev)
    d = _open(db)
    fd.save_group(draft_store(db), d.id, d.rev, {"escorted": True}, world["g1"])
    fp.publish(db, None, d.id, d.rev)
    assert fund_on(db, dt.date(2093, 3, 2)).groups[world["g1"]].escorted is True      # перенесено
    assert fund_on(db, dt.date(2093, 3, 2)).units[world["u1"]].floor == "9"


def test_apply_file_sets_group_escorted(db, world):
    from app.modules.fund.application import fund_xlsx as fx
    d = _open(db)
    parsed, errs = fx.parse_fund(fx.export_fund(snapshot_of(db, d.id), []))
    assert errs == []
    for g in parsed.groups:
        g.escorted = g.id == world["g2"]
    out, _ = fd.apply_file(draft_store(db), d.id, d.rev, parsed)
    assert [e["id"] for e in out.groups] == [world["g2"]]
    assert snapshot_of(db, d.id).groups[world["g2"]].escorted is True


def test_unit_details_history_and_links(db, world):
    d, store = _open(db), draft_store(db)
    a, b = world["u1"], world["u2"]
    details = {"area": 42.5, "bedrooms": 0, "capacity": 3, "linked_unit_id": a}
    fd.save_unit(store, d.id, d.rev, {**details, "group_id": world["g2"]}, b)
    assert fd.diff(store, world["v0"], d.id).units[-1]["after"].items() >= details.items()
    fp.publish(db, None, d.id, d.rev)
    assert fund_on(db, D).units[a].linked_unit_id == b
    assert fund_on(db, V0).units[a].linked_unit_id is None
    new = _open(db, D)
    fd.save_unit(store, new.id, new.rev, {"area": None}, b)
    fd.retire_unit(store, new.id, new.rev, a)
    unit = snapshot_of(db, new.id).units[b]
    assert unit.area is unit.linked_unit_id is None
    assert unit.capacity == 3 and unit.bedrooms == 0


def test_unit_details_later_conflict(db, world):
    store = draft_store(db)
    later = _open(db, dt.date(2093, 3, 1))
    fd.save_unit(store, later.id, later.rev, {"floor": "9"}, world["u1"])
    fp.publish(db, None, later.id, later.rev)
    d = _open(db)
    fd.save_unit(store, d.id, d.rev, {"group_id": world["g2"], "linked_unit_id": world["u1"],
                                      "capacity": 2}, world["u2"])
    out = fp.publish(db, None, d.id, d.rev)
    assert out.skipped
    units = snapshot_of(db, later.id).units
    assert all(u.linked_unit_id is None for u in units.values())
    assert units[world["u2"]].capacity == 2


@pytest.mark.parametrize("target", ["u1", "u2"])
def test_unit_details_reject_self_and_different_node(db, world, target):
    d = _open(db)
    with pytest.raises(FundError):
        fd.save_unit(draft_store(db), d.id, d.rev, {"linked_unit_id": world[target]}, world["u1"])


def test_unit_details_excel_legacy_update(db, world):
    import io

    from openpyxl import load_workbook

    from app.modules.fund.application import fund_xlsx as fx

    d, store = _open(db), draft_store(db)
    a, b = world["u1"], world["u2"]
    fd.save_unit(store, d.id, d.rev, {"area": 30, "linked_unit_id": b, "group_id": world["g1"]}, a)
    data = fx.export_fund(snapshot_of(db, d.id), store.flags())
    parsed, errors = fx.parse_fund(data)
    assert not errors
    parsed.units[0].capacity = 7
    fd.apply_file(store, d.id, d.rev, parsed)
    book = load_workbook(io.BytesIO(data))
    book["Объекты"].delete_cols(7, 4)
    old = io.BytesIO()
    book.save(old)
    parsed, errors = fx.parse_fund(old.getvalue())
    assert not errors
    parsed.units[0].label = "4010"
    fd.apply_file(store, d.id, d.rev, parsed)
    unit = snapshot_of(db, d.id).units[a]
    assert world["flag"] in unit.flags
    assert (unit.label, unit.area, unit.capacity, unit.linked_unit_id) == ("4010", 30, 7, b)
    parsed.units[0].floor = "9"
    with pytest.raises(fd.FundFileError, match="дверь"):
        fd.apply_file(store, d.id, d.rev, parsed)


def test_unit_details_link_and_unlink_on_later_versions(db, world):
    store = draft_store(db)
    a, b = world["u1"], world["u2"]
    later = _open(db, dt.date(2093, 3, 1))
    fp.publish(db, None, later.id, later.rev)
    d = _open(db)
    fd.save_unit(store, d.id, d.rev, {"group_id": world["g2"], "linked_unit_id": a}, b)
    fp.publish(db, None, d.id, d.rev)
    assert snapshot_of(db, later.id).units[a].linked_unit_id == b
    d = _open(db, D)
    fd.save_unit(store, d.id, d.rev, {"linked_unit_id": None}, a)
    fp.publish(db, None, d.id, d.rev)
    assert all(u.linked_unit_id is None for u in snapshot_of(db, later.id).units.values())


def test_unit_details_later_keeps_own_pair(db, world):
    store = draft_store(db)
    a, b = world["u1"], world["u2"]
    later = _open(db, dt.date(2093, 3, 1))
    fd.save_unit(store, later.id, later.rev, {"group_id": world["g2"], "linked_unit_id": a}, b)
    with pytest.raises(FundError, match="уже есть дверь"):
        fd.save_unit(store, later.id, later.rev, {"label": "4005", "category_id": world["a"],
                     "group_id": world["g2"], "floor": "4", "linked_unit_id": a}, None)
    fp.publish(db, None, later.id, later.rev)
    d = _open(db)
    fd.save_unit(store, d.id, d.rev, {"floor": "8"}, a)
    out = fp.publish(db, None, d.id, d.rev)
    assert out.skipped
    unit = snapshot_of(db, later.id).units[a]
    assert (unit.linked_unit_id, unit.floor) == (b, "4")


def test_unit_details_reset_assigns_fresh_ids(db, world, monkeypatch):
    from app.modules.fund.application import fund_xlsx as fx
    from app.modules.stays.application.fund_reset import plan_load

    store, d = draft_store(db), _open(db)
    fd.save_unit(store, d.id, d.rev, {"group_id": world["g1"], "area": 60.5, "bedrooms": 2, "capacity": 4,
                                      "linked_unit_id": world["u2"]}, world["u1"])
    parsed, errors = fx.parse_fund(fx.export_fund(snapshot_of(db, d.id), []))
    assert not errors
    plan, errors = plan_load(parsed, store.kinds())
    assert not errors
    destination = db.get(FundVersion, world["v0"])
    store.drop_states(destination.id)
    db.flush()
    monkeypatch.setattr(fd, "INITIAL_DATE", V0)
    fd.seed_initial(store, **plan)
    saved = {u.label: u for u in snapshot_of(db, destination.id).units.values()}
    a, b = saved["4003"], saved["4004"]
    assert a.id != world["u1"] and b.id != world["u2"]
    assert (a.area, a.bedrooms, a.capacity, a.linked_unit_id, b.linked_unit_id) == (60.5, 2, 4, b.id, a.id)


def test_unit_details_later_explicit_unlink_prevents_reassignment(db, world):
    store, d = draft_store(db), _open(db)
    a, b = world["u1"], world["u2"]
    fd.save_unit(store, d.id, d.rev, {"group_id": world["g2"], "linked_unit_id": a}, b)
    fp.publish(db, None, d.id, d.rev)
    later = _open(db, dt.date(2093, 3, 1))
    fd.save_unit(store, later.id, later.rev, {"linked_unit_id": None}, a)
    fp.publish(db, None, later.id, later.rev)
    d = _open(db, D)
    new = fd.save_unit(store, d.id, d.rev, {"label": "4005", "category_id": world["a"],
                     "group_id": world["g2"], "floor": "4"}, None)
    fd.save_unit(store, d.id, d.rev, {"linked_unit_id": new}, a)
    fp.publish(db, None, d.id, d.rev)
    units = snapshot_of(db, later.id).units
    assert units[a].linked_unit_id is units[new].linked_unit_id is None


def test_unit_details_omitted_area_column(db, world):
    import io

    from openpyxl import load_workbook

    from app.modules.fund.application import fund_xlsx as fx

    d, store = _open(db), draft_store(db)
    fd.save_unit(store, d.id, d.rev, {"area": 33}, world["u1"])
    book = load_workbook(io.BytesIO(fx.export_fund(snapshot_of(db, d.id), store.flags())))
    units = book["Объекты"]
    units.delete_cols(7)
    units["H2"] = 3
    data = io.BytesIO()
    book.save(data)
    parsed, errors = fx.parse_fund(data.getvalue())
    assert not errors
    fd.apply_file(store, d.id, d.rev, parsed)
    unit = snapshot_of(db, d.id).units[world["u1"]]
    assert unit.area == 33 and unit.capacity == 3 and world["flag"] in unit.flags
