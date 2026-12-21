"""API версий фонда: снимок на дату, черновик, публикация, справочник флагов."""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update

from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.application import fund_screen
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
from app.modules.stays.adapters.orm import Assignment
from tests.stays.helpers import API, kind_id, make_category, uniq


@pytest.fixture(autouse=True)
def _clean(db):
    """Версии, созданные тестом (черновик и опубликованные), снимаются: схемные тесты миграции
    не терпят лишних версий в общей базе."""
    before = set(db.scalars(select(FundVersion.id)))
    top = {m: db.scalar(select(func.coalesce(func.max(m.id), 0))) for m in (Unit, Category, FundGroup)}
    yield
    db.rollback()
    ids = [i for i in db.scalars(select(FundVersion.id)) if i not in before]
    db.execute(update(FundVersion).where(FundVersion.base_version_id.in_(ids)).values(base_version_id=None))
    db.execute(delete(UnitLineage).where(UnitLineage.version_id.in_(ids)))
    for model in (UnitStateFlag, UnitState, GroupState, CategoryState):
        db.execute(delete(model).where(model.version_id.in_(ids)))
    db.execute(delete(FundVersion).where(FundVersion.id.in_(ids)))
    # публикация на сегодня заменяет снимок прежней версии сегодня (та же строка) — новые
    # сущности теста снимаются и из неё, и из назначений, сделанных распределением
    new_units = select(Unit.id).where(Unit.id > top[Unit])
    db.execute(delete(Assignment).where(Assignment.unit_id.in_(new_units)))
    db.execute(delete(UnitLineage).where(UnitLineage.unit_id.in_(new_units) | UnitLineage.predecessor_id.in_(new_units)))
    db.execute(delete(UnitStateFlag).where(UnitStateFlag.unit_id.in_(new_units)))
    db.execute(delete(UnitState).where(UnitState.unit_id.in_(new_units)
                                       | UnitState.category_id.in_(select(Category.id).where(Category.id > top[Category]))))
    db.execute(update(GroupState).where(GroupState.parent_id > top[FundGroup]).values(parent_id=None))
    db.execute(delete(GroupState).where(GroupState.group_id > top[FundGroup]))
    db.execute(delete(CategoryState).where(CategoryState.category_id > top[Category]))
    test_flags = select(UnitFlag.id).where(UnitFlag.title.like("апи-флаг-%"))
    db.execute(delete(UnitStateFlag).where(UnitStateFlag.flag_id.in_(test_flags)))
    db.execute(delete(UnitFlag).where(UnitFlag.title.like("апи-флаг-%")))
    for model, last in top.items():
        db.execute(delete(model).where(model.id > last))
    db.commit()


def _today(db) -> str:
    return fd.local_date().isoformat()


def test_setup_required_for_draft_writes(names_client, manager_client):
    for c in (names_client, manager_client):            # только просмотр / старший батлер без stays.setup
        assert c.post(f"{API}/fund/draft", json={"valid_from": "2090-01-01"}).status_code == 403
        assert c.post(f"{API}/fund/draft/categories", json={"rev": 1}).status_code == 403
        assert c.post(f"{API}/fund/draft/publish", json={"rev": 1}).status_code == 403
        assert c.post(f"{API}/fund/flags", json={"title": "x"}).status_code == 403
        assert c.delete(f"{API}/fund/versions/1").status_code == 403


def test_snapshot_readable_by_occupancy(occupancy_client, manager_role_client, db):
    cat = make_category(manager_role_client, n_units=1)
    r = occupancy_client.get(f"{API}/fund/snapshot", params={"date": _today(db)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert {"version", "categories", "groups", "units", "flags"} <= set(body)
    assert {"id", "valid_from", "status", "rev"} <= set(body["version"])
    assert cat["id"] in [c["id"] for c in body["categories"]]
    unit = next(u for u in body["units"] if u["id"] == cat["units"][0]["id"])
    assert unit["flags"] == [] and unit["path"] == []
    assert occupancy_client.get(f"{API}/fund/snapshot").status_code == 422        # ни date, ни version_id
    assert occupancy_client.get(f"{API}/fund/versions").status_code == 200


def test_snapshot_on_date_returns_404_if_version_is_deleted(app_stack, manager_role_client, admin_client, monkeypatch):
    date = (fd.local_date() + dt.timedelta(days=40)).isoformat()
    opened = admin_client.post(f"{API}/fund/draft", json={"valid_from": date})
    assert opened.status_code == 200, opened.text
    draft = opened.json()
    published = admin_client.post(f"{API}/fund/draft/publish", json={"draft_id": draft["id"], "rev": draft["rev"]})
    assert published.status_code == 200, published.text
    version_id = published.json()["result"]["version"]["id"]

    path = f"{API}/fund/snapshot"
    reader = TestClient(app_stack["app"], raise_server_exceptions=False)
    reader.cookies.update(manager_role_client.cookies)
    before = reader.get(path, params={"date": date})
    assert before.status_code == 200, before.text
    assert before.json()["version"]["id"] == version_id

    read_fund = fund_screen.fund_at

    def read_then_delete(session, requested_date):
        snapshot = read_fund(session, requested_date)
        # Другая HTTP-сессия удаляет версию и фиксирует транзакцию до следующего чтения.
        removed = admin_client.delete(f"{API}/fund/versions/{version_id}", params={"published": 1})
        assert removed.status_code == 200, removed.text
        return snapshot

    monkeypatch.setattr(fund_screen, "fund_at", read_then_delete)
    response = reader.get(path, params={"date": date})
    assert response.status_code == 404, response.text
    assert response.json() == {"detail": "Версии фонда нет"}


def test_old_crud_endpoints_gone(manager_role_client):
    assert manager_role_client.post(f"{API}/categories", json={"code": "X"}).status_code in (404, 405)
    assert manager_role_client.put(f"{API}/categories/1", json={}).status_code in (404, 405)
    assert manager_role_client.delete(f"{API}/categories/1").status_code in (404, 405)
    assert manager_role_client.post(f"{API}/units", json={"label": "X"}).status_code in (404, 405)
    assert manager_role_client.put(f"{API}/units/1", json={}).status_code in (404, 405)
    assert manager_role_client.delete(f"{API}/units/1").status_code in (404, 405)


@pytest.mark.parametrize("action", ["move", "publish", "preview", "retire"])
def test_stale_command_cannot_change_a_replacement_draft(manager_role_client, admin_client, action):
    old = manager_role_client.post(f"{API}/fund/draft", json={"valid_from": "2094-03-01"}).json()
    removed = admin_client.delete(f"{API}/fund/versions/{old['id']}", params={"rev": old["rev"]})
    assert removed.status_code == 200, removed.text
    replacement = admin_client.post(f"{API}/fund/draft", json={"valid_from": "2094-04-01"}).json()
    assert replacement["id"] != old["id"] and replacement["rev"] == old["rev"]
    target = {"draft_id": old["id"], "rev": old["rev"]}
    before = manager_role_client.get(f"{API}/fund/snapshot", params={"version_id": replacement["id"]}).json()
    if action == "move":
        stale = manager_role_client.patch(f"{API}/fund/draft", json={**target, "valid_from": "2094-05-01"})
    elif action == "retire":
        unit_id = before["units"][0]["id"]
        stale = manager_role_client.delete(f"{API}/fund/draft/units/{unit_id}", params=target)
    else:
        stale = manager_role_client.post(f"{API}/fund/draft/publish", params={"preview": action == "preview"},
                                         json=target)
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "stale_fund_draft"
    after = manager_role_client.get(f"{API}/fund/snapshot", params={"version_id": replacement["id"]}).json()
    assert after == before


def test_draft_delete_rejects_stale_revision_and_published_version(manager_role_client, admin_client):
    draft = manager_role_client.post(f"{API}/fund/draft", json={"valid_from": "2094-03-01"}).json()
    path = f"{API}/fund/versions/{draft['id']}"
    target = {"draft_id": draft["id"], "rev": draft["rev"]}
    assert manager_role_client.delete(path, params={"published": 1}).status_code == 422
    changed = admin_client.patch(f"{API}/fund/draft", json={**target, "valid_from": "2094-04-01"})
    assert changed.status_code == 200, changed.text
    assert manager_role_client.delete(path, params={"rev": draft["rev"]}).status_code == 409
    rev = changed.json()["rev"]
    published = admin_client.post(f"{API}/fund/draft/publish", json={**target, "rev": rev})
    assert published.status_code == 200, published.text
    assert published.json()["result"]["version"]["id"] == draft["id"]
    assert manager_role_client.delete(path, params={"rev": rev}).status_code == 409
    # A browser with a pre-update form sends a bare DELETE for a draft.
    assert manager_role_client.delete(path).status_code == 422
    assert manager_role_client.get(f"{API}/fund/snapshot", params={"version_id": draft["id"]}).json()[
        "version"]["status"] == "published"


def test_racing_draft_changes_do_not_both_save(manager_role_client, admin_client):
    draft = manager_role_client.post(f"{API}/fund/draft", json={"valid_from": "2094-03-01"}).json()
    start = Barrier(2)

    def change(client, date):
        start.wait(timeout=10)
        return client.patch(f"{API}/fund/draft",
                            json={"draft_id": draft["id"], "rev": draft["rev"], "valid_from": date})

    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(change, manager_role_client, "2094-04-01")
        right = pool.submit(change, admin_client, "2094-05-01")
    responses = [left.result(), right.result()]
    assert sorted(r.status_code for r in responses) == [200, 409]
    rejected = next(r.json() for r in responses if r.status_code == 409)
    assert rejected["detail"]["code"] == "stale_fund_draft"
    accepted = next(r.json() for r in responses if r.status_code == 200)
    snap = admin_client.get(f"{API}/fund/snapshot", params={"version_id": draft["id"]}).json()["version"]
    assert (snap["valid_from"], snap["rev"]) == (accepted["valid_from"], draft["rev"] + 1)


def test_publish_flow_via_api(manager_role_client, db):
    c = manager_role_client
    opened = c.post(f"{API}/fund/draft", json={"valid_from": _today(db), "note": "тест"})
    assert opened.status_code == 200, opened.text
    draft_id, rev = opened.json()["id"], opened.json()["rev"]
    assert c.post(f"{API}/fund/draft", json={"valid_from": _today(db)}).status_code == 409   # черновик один
    code = "T" + uniq()
    cat = c.post(f"{API}/fund/draft/categories", json={"draft_id": draft_id, "rev": rev, "code": code, "title": code,
                                                       "kind_id": kind_id("villa"), "weight": 3})
    assert cat.status_code == 200, cat.text
    rev = cat.json()["rev"]
    assert rev == opened.json()["rev"] + 1
    unit = c.post(f"{API}/fund/draft/units", json={"draft_id": draft_id, "rev": rev, "label": code + "-1",
                                                   "category_id": cat.json()["id"]})
    assert unit.status_code == 200, unit.text
    rev = unit.json()["rev"]
    stale = c.put(f"{API}/fund/draft/units/{unit.json()['id']}", json={
        "draft_id": draft_id, "rev": rev - 1, "label": code + "-2", "category_id": cat.json()["id"]})
    assert stale.status_code == 409
    diff = c.get(f"{API}/fund/draft/diff").json()
    assert [e["id"] for e in diff["units"]] == [unit.json()["id"]] and diff["units"][0]["kind"] == "added"
    assert c.post(f"{API}/fund/draft/publish", json={"draft_id": draft_id, "rev": rev - 1}).status_code == 409
    pub = c.post(f"{API}/fund/draft/publish", json={"draft_id": draft_id, "rev": rev})
    assert pub.status_code == 200, pub.text
    snap = c.get(f"{API}/fund/snapshot", params={"date": _today(db)}).json()
    assert unit.json()["id"] in [u["id"] for u in snap["units"]]
    assert snap["version"]["status"] == "published"
    assert c.get(f"{API}/fund/draft/diff").status_code == 409                     # черновика больше нет
    assert not [v for v in c.get(f"{API}/fund/versions").json() if v["status"] == "draft"]


def test_group_split_merge_and_flags_via_api(manager_role_client, db):
    c = manager_role_client
    opened = c.post(f"{API}/fund/draft", json={"valid_from": _today(db)}).json()
    draft_id, rev = opened["id"], opened["rev"]

    def call(method, path, **body):
        nonlocal rev
        r = c.request(method, f"{API}/fund/draft/{path}", json={"draft_id": draft_id, "rev": rev, **body})
        assert r.status_code == 200, r.text
        rev = r.json()["rev"]
        return r.json()

    code = "T" + uniq()
    cat = call("POST", "categories", code=code, title=code, kind_id=kind_id("room"), weight=1)["id"]
    grp = call("POST", "groups", title="Корпус " + code)["id"]
    u = call("POST", "units", label=code + "-A", category_id=cat, group_id=grp, floor="2")["id"]
    parts = call("POST", f"units/{u}/split", parts=[{"label": code + "-B"}, {"label": code + "-C"}])["ids"]
    assert len(parts) == 2
    merged = call("POST", "units/merge", unit_ids=parts, label=code + "-D")["id"]
    flag = c.post(f"{API}/fund/flags", json={"title": "апи-флаг-" + uniq()}).json()["id"]
    call("PUT", "flags", flag_id=flag, unit_ids=[merged], value=True)
    snap = c.get(f"{API}/fund/snapshot", params={"version_id": draft_id}).json()
    unit = next(x for x in snap["units"] if x["id"] == merged)
    assert unit["flags"] == [flag] and unit["path"] == [grp] and unit["floor"] == "2"
    assert next(g for g in snap["groups"] if g["id"] == grp)["path"] == [grp]
    # устаревший rev в DELETE (query) — 409; актуальный — выводит объект
    assert c.delete(f"{API}/fund/draft/units/{merged}", params={"draft_id": draft_id, "rev": rev - 1}).status_code == 409
    r = c.delete(f"{API}/fund/draft/units/{merged}", params={"draft_id": draft_id, "rev": rev})
    assert r.status_code == 200 and r.json()["rev"] == rev + 1
    assert c.patch(f"{API}/fund/draft", json={"draft_id": draft_id, "rev": rev + 1, "valid_from": "2000-01-01"}).status_code == 422
    nxt = (dt.date.fromisoformat(_today(db)) + dt.timedelta(days=1)).isoformat()   # в интервале той же базы
    assert c.patch(f"{API}/fund/draft", json={"draft_id": draft_id, "rev": rev + 1, "valid_from": nxt}).status_code == 200


def test_validation_errors(manager_role_client, db):
    c = manager_role_client
    assert c.post(f"{API}/fund/draft/categories", json={"draft_id": 999999, "rev": 1, "code": "X", "title": "x", "kind_id": kind_id("room"),
                                                        "weight": 1, "sort_order": 3_000_000_000}).status_code == 422
    assert c.post(f"{API}/fund/draft/categories", json={"draft_id": 999999, "rev": 1, "code": "X", "title": "x", "kind_id": "castle",
                                                        "weight": 1}).status_code == 422
    assert c.post(f"{API}/fund/draft/units", json={"draft_id": 999999, "rev": 1, "label": "U", "category_id": 1}).status_code == 409  # черновика нет
    assert c.post(f"{API}/fund/draft/units/1/split", json={"draft_id": 999999, "rev": 1, "parts": [{"label": "a"}]}).status_code == 422  # одна часть
    for url in (f"{API}/fund/snapshot", f"{API}/fund/export"):              # раньше первой версии фонда
        r = c.get(url, params={"date": "1999-12-31"})
        assert r.status_code == 422 and r.json()["detail"] == "дата раньше начала фонда"


def test_repeated_ids_in_merge_and_flags_via_api(manager_role_client, db):
    c = manager_role_client
    opened = c.post(f"{API}/fund/draft", json={"valid_from": _today(db)}).json()
    draft_id, rev = opened["id"], opened["rev"]

    def call(method, path, **body):
        nonlocal rev
        r = c.request(method, f"{API}/fund/draft/{path}", json={"draft_id": draft_id, "rev": rev, **body})
        assert r.status_code == 200, r.text
        rev = r.json()["rev"]
        return r.json()

    code = "T" + uniq()
    cat = call("POST", "categories", code=code, title=code, kind_id=kind_id("room"), weight=1)["id"]
    a, b = (call("POST", "units", label=f"{code}-{i}", category_id=cat)["id"] for i in (1, 2))
    flag = c.post(f"{API}/fund/flags", json={"title": "апи-флаг-" + uniq()}).json()["id"]
    call("PUT", "flags", flag_id=flag, unit_ids=[a, a], value=True)
    merged = call("POST", "units/merge", unit_ids=[a, b, b], label=code + "-M")["id"]
    assert merged not in (a, b)


def test_delete_version_rules(manager_role_client, db):
    first = min(v["valid_from"] for v in manager_role_client.get(f"{API}/fund/versions").json())
    vid = next(v["id"] for v in manager_role_client.get(f"{API}/fund/versions").json()
               if v["valid_from"] == first)
    assert manager_role_client.delete(f"{API}/fund/versions/{vid}", params={"published": 1}).status_code == 409
    assert manager_role_client.delete(f"{API}/fund/versions/999999", params={"published": 1}).status_code == 422


def test_flag_dictionary_crud(manager_role_client, db):
    c = manager_role_client
    title = "апи-флаг-" + uniq()
    r = c.post(f"{API}/fund/flags", json={"title": title, "color": "#112233"})
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    assert c.post(f"{API}/fund/flags", json={"title": title}).status_code == 409           # дубль
    assert c.post(f"{API}/fund/flags", json={"title": "x", "color": "red"}).status_code == 422
    assert c.put(f"{API}/fund/flags/{fid}", json={"title": title + "!", "color": "#445566"}).status_code == 200
    flags = c.get(f"{API}/fund/snapshot", params={"date": _today(db)}).json()["flags"]
    row = next(f for f in flags if f["id"] == fid)
    assert row["title"] == title + "!" and row["color"] == "#445566" and row["archived"] is False
    assert c.put(f"{API}/fund/flags/{fid}/archive", json={"archived": True}).status_code == 200
    flags = c.get(f"{API}/fund/snapshot", params={"date": _today(db)}).json()["flags"]
    assert next(f for f in flags if f["id"] == fid)["archived"] is True
    assert c.delete(f"{API}/fund/flags/{fid}").status_code == 200
    assert db.scalar(select(UnitFlag.id).where(UnitFlag.id == fid)) is None
    assert c.delete(f"{API}/fund/flags/{fid}").status_code == 422


def test_draft_diff_lists_lineage_of_split_units(manager_role_client, db):
    """«новый · из 12134»: у объектов, полученных делением, в diff черновика — откуда они."""
    from tests.stays.helpers import make_category

    c = manager_role_client
    cat = make_category(c, n_units=1)
    src = cat["units"][0]
    opened = c.post(f"{API}/fund/draft", json={"valid_from": _today(db)})
    assert opened.status_code == 200, opened.text
    draft_id, rev = opened.json()["id"], opened.json()["rev"]
    try:
        split = c.post(f"{API}/fund/draft/units/{src['id']}/split", json={
            "draft_id": draft_id, "rev": rev, "parts": [{"label": src["label"] + "a"}, {"label": src["label"] + "b"}]})
        assert split.status_code == 200, split.text
        rev = split.json()["rev"]
        diff = c.get(f"{API}/fund/draft/diff").json()
        added = {e["id"]: e for e in diff["units"] if e["kind"] == "added"}
        assert set(added) == set(split.json()["ids"])
        assert all(e["from"] == [src["label"]] for e in added.values())
        assert all(e["from"] is None for e in diff["units"] if e["kind"] != "added")
    finally:
        c.delete(f"{API}/fund/versions/{draft_id}", params={"rev": rev})


def test_unit_series_atomic_and_assign(admin_client, names_client):
    root = f"{API}/fund"
    url = root + "/draft/series"
    draft = admin_client.post(root + "/draft", json={"valid_from": "2094-05-01"}).json()
    target = {"draft_id": draft["id"], "rev": draft["rev"]}

    def snapshot():
        return admin_client.get(root + "/snapshot", params={"version_id": draft["id"]}).json()

    def create(*rows):
        return admin_client.post(url, json={**target, "units": rows})

    base = snapshot()
    cat = base["categories"][0]["id"]
    a = {"category_id": cat, "label": "C-301", "floor": "3"}
    b = {**a, "label": "C-303", "area": 42.5}
    assert names_client.post(url, json={**target, "units": [a]}).status_code == 403
    assert create(a, a).status_code == 409
    assert create(a, {**b, "category_id": -1}).status_code == 422
    assert create({**a, "group_id": -1}).status_code == 422
    assert create({**a, "flags": [-1]}).status_code == 422
    assert create({**a, "extra": "?"}).status_code == 422
    assert create({**a, "linked_label": "missing"}).status_code == 422
    assert snapshot() == base
    f = admin_client.post(root + "/flags", json={"title": "апи-флаг-" + uniq()}).json()["id"]
    result = create({**a, "linked_label": b["label"], "flags": [f]}, b)
    assert result.status_code == 200, result.text
    assert create(a).status_code == 409
    ids = result.json()["ids"]
    target["rev"] += 1
    rows = {u["id"]: u for u in snapshot()["units"]}
    assert rows[ids[0]]["area"] is None and rows[ids[1]]["area"] == 42.5
    assert rows[ids[1]]["linked_unit_id"] == ids[0]
    assert create(a).status_code == 409
    assign = root + "/draft/assign-features"
    data = {"flags": [f], "unit_ids": ids}
    assert admin_client.put(assign, json={**target, **data, "unit_ids": [-1]}).status_code == 422
    assert admin_client.put(assign, json={**target, **data}).status_code == 200
    assert all(f in u["flags"] for u in snapshot()["units"] if u["id"] in ids)
    target["rev"] += 1
    assert admin_client.put(assign, json={**target, **data, "remove": True}).status_code == 200
    assert all(f not in u["flags"] for u in snapshot()["units"] if u["id"] in ids)


def test_series_rejects_overlapping_links(admin_client):
    root = f"{API}/fund"
    draft = admin_client.post(root + "/draft", json={"valid_from": "2094-05-01"}).json()
    url = root + "/snapshot?version_id=" + str(draft["id"])
    base = admin_client.get(url).json()
    units = [{"category_id": base["categories"][0]["id"], "label": name, "linked_label": peer}
             for name, peer in [("S101", "S102"), ("S102", "S103"), ("S103", None)]]
    result = admin_client.post(root + "/draft/series",
                               json={"draft_id": draft["id"], "rev": draft["rev"], "units": units})
    assert result.status_code == 422
    assert admin_client.get(url).json() == base


def test_series_assign_replaces_only_selected_group(admin_client):
    root = f"{API}/fund"
    group = admin_client.post(root + "/flag-groups", json={
        "title": "Вид " + uniq(), "multiple": False, "required": False,
        "show": True, "symbol": "≋", "color": "#123456", "sort_order": 10,
    }).json()["id"]
    try:
        flags = [admin_client.post(root + "/flags", json={
            "title": "апи-флаг-" + uniq(), "group_id": gid,
        }).json()["id"] for gid in (group, group, None)]
        draft = admin_client.post(root + "/draft", json={"valid_from": "2094-05-02"}).json()
        url = root + "/snapshot?version_id=" + str(draft["id"])
        cat = admin_client.get(url).json()["categories"][0]["id"]
        target = {"draft_id": draft["id"], "rev": draft["rev"]}
        item = {"label": "F-102", "category_id": cat, "flags": [flags[0], flags[2]]}
        saved = admin_client.post(root + "/draft/series", json={**target, "units": [item]}).json()
        result = admin_client.put(root + "/draft/assign-features", json={
            **target, "rev": saved["rev"], "unit_ids": saved["ids"], "flags": [flags[1]],
        })
        assert result.status_code == 200
        row = next(u for u in admin_client.get(url).json()["units"] if u["id"] == saved["ids"][0])
        assert set(row["flags"]) == set(flags[1:])
        for action in ("add", "replace"):
            rejected = admin_client.put(root + "/draft/assign-features", json={
                **target, "rev": result.json()["rev"], "unit_ids": saved["ids"],
                "action": action, "flags": flags[:2],
            })
            assert rejected.status_code == 422
        changed = admin_client.put(root + "/draft/assign-features", json={
            **target, "rev": result.json()["rev"], "unit_ids": saved["ids"],
            "action": "add", "flags": [flags[0]],
        })
        assert changed.status_code == 200
        row = next(u for u in admin_client.get(url).json()["units"] if u["id"] == saved["ids"][0])
        assert set(row["flags"]) == {flags[0], flags[2]}
    finally:
        for fid in flags[:2]:
            admin_client.put(f"{root}/flags/{fid}", json={"title": "апи-флаг-" + uniq(), "group_id": None})
        admin_client.delete(f"{root}/flag-groups/{group}")


def test_assign_features_rejects_mixed_and_incomplete_payloads(admin_client, names_client):
    url = f"{API}/fund/draft/assign-features"
    target = {"draft_id": 999999999, "rev": 1, "unit_ids": [1]}
    keep = {"action": "keep", "category_id": 1}
    assert names_client.put(url, json={**target, **keep}).status_code == 403
    for invalid in (
        {"action": "keep"}, {**keep, "flags": []}, {**keep, "extra": 1},
        {**keep, "unit_ids": []}, {**keep, "unit_ids": [1] * 3001},
        {"action": "add", "flags": []}, {"action": "remove", "flags": []},
        {"action": "replace"}, {"action": "replace", "flags": None},
        {"action": "replace", "flags": [], "category_id": None},
        {"action": "add", "flags": [1], "remove": False},
        {"category_id": 1, "flags": [1]}, {"action": None, "flags": [1]},
    ):
        assert admin_client.put(url, json={**target, **invalid}).status_code == 422, invalid
