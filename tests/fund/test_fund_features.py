"""Правила выбора особенностей перед публикацией и совместимость старых клиентов."""
import pytest

from app.modules.fund.application import fund_drafts as fd
from app.modules.fund.application.fund import FundError, draft_store
from app.modules.fund.application.fund_forms import FlagIn
from app.modules.fund.domain import snapshots
from tests.fund.test_fund_drafts import D, world  # noqa: F401


def test_legacy_flag_omits_group_but_explicit_null_detaches():
    assert "group_id" not in FlagIn(title="Море").model_dump(exclude_unset=True)
    assert FlagIn(title="Море", group_id=None).model_dump(exclude_unset=True) == {"title": "Море", "group_id": None}


def test_required_single_choice_and_unrelated_flags():
    rule = snapshots.FlagRule("Вид", False, True, frozenset({1, 2}))
    assert rule.violation({3}) and rule.violation({1, 2})
    assert rule.violation({1, 3}) is None
    optional = snapshots.FlagRule("Удобства", True, False, frozenset({1, 2}))
    assert optional.violation(set()) is None
    assert optional.violation({1, 2}) is None


def test_group_dictionary_and_flag_assignment(manager_role_client, manager_client):
    client = manager_role_client
    path = "/api/stays/fund/flag-groups"
    flags = "/api/stays/fund/flags"
    group = dict(title="Вид тест", multiple=False, required=False, show=True, symbol="★", color="#abc123", sort_order=7)
    assert manager_client.post(path, json=group).status_code == 403
    assert client.post(path, json={**group, "typo": True}).status_code == 422
    assert client.post(path, json={**group, "title": " "}).status_code == 422
    assert client.put(f"{path}/99999999", json=group).status_code == 422
    assert client.delete(f"{path}/99999999").status_code == 422
    assert client.post(flags, json={"title": "Море", "group_id": 99999999}).status_code == 422
    gid = client.post(path, json=group).json()["id"]
    url = f"{path}/{gid}"
    try:
        assert client.post(path, json={**group, "title": "вид тест"}).status_code == 409
        group.update(show=False, multiple=True)
        assert client.put(url, json=group).json() == {"id": gid}
        flag = {"title": "Вид на море тест"}
        fid = client.post(flags, json={**flag, "group_id": gid}).json()["id"]
        try:
            assert client.delete(url).status_code == 409
            assert client.put(f"{flags}/{fid}", json=flag).status_code == 200
            snap = client.get("/api/stays/fund/snapshot?date=2090-01-01").json()
            assert {**group, "id": gid} in snap["flag_groups"]
            assert next(f["group_id"] for f in snap["flags"] if f["id"] == fid) == gid
            assert client.put(f"{flags}/{fid}", json={**flag, "group_id": None}).status_code == 200
            assert client.delete(url).status_code == 200
        finally:
            client.delete(f"{flags}/{fid}")
    finally:
        client.delete(url)


@pytest.fixture()
def required_view(db, world):
    store = draft_store(db)
    group = store.new_flag_group()
    group.title, group.required, group.multiple = "Вид", True, False
    group.symbol, group.show, group.sort_order, group.color = "★", True, 1, "#ffffff"
    store.flush()
    flag = store.flag(world["flag"])
    flag.group_id = group.id
    store.flush()
    return store, group, flag


def test_publish_checks_entire_draft_and_keeps_history(required_view, world):
    store, group, _ = required_view
    second = fd.save_flag(store, {"title": "Вид на парк", "group_id": group.id}, None)
    draft = fd.open_draft(store, D, None)
    with pytest.raises(FundError, match="4004"):
        fd.publish_data(store, draft.id, draft.rev)
    fd.set_flag(store, draft.id, draft.rev, second, [world["u1"], world["u2"]], True)
    with pytest.raises(FundError, match="4003"):
        fd.publish_data(store, draft.id, draft.rev)
    fd.set_flag(store, draft.id, draft.rev, second, [world["u1"]], False)
    fd.publish_data(store, draft.id, draft.rev)
    assert store.snapshot(world["v0"]).units[world["u2"]].flags == frozenset()
    assert store.snapshot(draft.id).units[world["u2"]].flags == {second}


def test_initial_load_keeps_flag_membership_and_checks_before_wipe(db, required_view):
    from app.modules.stays.application import fund_reset as reset
    from tests.stays.test_fund_reset_branches import _parsed

    _, group, flag = required_view
    from app.modules.fund.application.fund_xlsx import ParsedFlag

    parsed = _parsed()
    parsed.flags.append(ParsedFlag(3, None, "Новая отметка " + flag.title, "#112233"))
    parsed.flags[0].title = flag.title
    parsed.units[0].flags = frozenset({flag.title})
    plan, errors = reset._replacement_plan(db, parsed)
    assert not errors
    assert plan["flags"][0]["group_id"] == group.id
    assert "group_id" not in plan["flags"][1]
    parsed.units[0].flags = frozenset()
    _, errors = reset._replacement_plan(db, parsed)
    assert any(e.row == 2 and "Вид" in e.message for e in errors)


def test_file_draft_must_meet_same_rule_before_publishing(required_view):
    from tests.stays.test_fund_reset_branches import _parsed

    store, _, flag = required_view
    draft = fd.open_draft(store, D, None)
    from app.modules.fund.application.fund_xlsx import ParsedFlag

    parsed = _parsed()
    parsed.flags.append(ParsedFlag(3, None, "Новая отметка " + flag.title, "#112233"))
    parsed.flags[0].title = flag.title
    parsed.units[0].flags = frozenset()
    fd.apply_file(store, draft.id, draft.rev, parsed)
    with pytest.raises(FundError, match="Вид"):
        fd.publish_data(store, draft.id, draft.rev)
    assert store.current_draft().id == draft.id


def test_series_rejects_two_views_in_single_choice_group(required_view, world):
    from app.modules.fund.application import fund_series

    store, group, flag = required_view
    second = fd.save_flag(store, {"title": "Парк у моря", "group_id": group.id}, None)
    active, single = fund_series._selections(store)
    assert single[second] == single[flag.id] == group.id
    with pytest.raises(FundError, match="одиночным выбором"):
        fund_series._check({second, flag.id}, active, single)


def test_batch_category_flags_and_revision(admin_client, world):
    root = "/api/stays/fund"
    draft = admin_client.post(root + "/draft", json={"valid_from": D.isoformat()}).json()
    ids = [world["u1"], world["u2"]]
    flag, a, b = world["flag"], world["a"], world["b"]
    target = {"draft_id": draft["id"], "rev": draft["rev"], "unit_ids": ids}
    url = root + "/draft/assign-features"

    def snapshot():
        return admin_client.get(root + "/snapshot", params={"version_id": draft["id"]}).json()

    before = snapshot()
    change = {**target, "action": "replace", "category_id": b, "flags": []}
    for invalid in ({"unit_ids": [ids[0], 999999999]}, {"category_id": 999999999}, {"flags": [999999999]}):
        assert admin_client.put(url, json={**change, **invalid}).status_code == 422
        assert snapshot() == before

    def save(payload, category, expected):
        response = admin_client.put(url, json={**target, **payload})
        target["rev"] += 1
        assert response.json() == {"rev": target["rev"]}, response.text
        data = snapshot()
        assert data["version"]["rev"] == target["rev"]
        rows = {u["id"]: u for u in data["units"]}
        assert [rows[i]["category_id"] for i in ids] == [category, category]
        assert [rows[i]["flags"] for i in ids] == expected

    save({"action": "keep", "category_id": b}, b, [[flag], []])
    assert admin_client.put(url, json=change).status_code == 409
    save({"action": "add", "category_id": a, "flags": [flag]}, a, [[flag], [flag]])
    save({"action": "remove", "flags": [flag]}, a, [[], []])
    save({"action": "replace", "flags": [flag]}, a, [[flag], [flag]])
    save({"action": "replace", "category_id": b, "flags": []}, b, [[], []])


def test_batch_rolls_back_audit_failure(admin_client, world, db, monkeypatch):
    root = "/api/stays/fund"
    draft = admin_client.post(root + "/draft", json={"valid_from": D.isoformat()}).json()
    url = f"{root}/snapshot?version_id={draft['id']}"
    before = admin_client.get(url).json()

    def fail(*args):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(type(draft_store(db)), "audit", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        admin_client.put(root + "/draft/assign-features", json={
            "draft_id": draft["id"], "rev": draft["rev"], "unit_ids": [world["u1"]],
            "action": "replace", "category_id": world["b"], "flags": [],
        })
    assert admin_client.get(url).json() == before
