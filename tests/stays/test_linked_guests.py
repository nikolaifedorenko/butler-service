"""Подбор связанных гостей ограничен составом брони и правами каждой карточки."""

import pytest

from app.modules.guests.adapters.family_read import SqlFamilyReader
from app.modules.guests.adapters.profiles import SqlProfiles

from .helpers import API, make_guest
from .test_mine_edit import _foreign, _link, _new, _own
from .test_mine_ownership import _line, ivanov_grant, stay  # noqa: F401


def _path(r):
    return f"{API}/reservations/{r['id']}/linked-guests"


def _get(client, r):
    response = client.get(_path(r))
    assert response.status_code == 200, response.text
    return response.json()


def test_edit_gate_and_ownership(stay, butlers, butler_client, manager_client, occupancy_client, ivanov_grant):
    other = _foreign(stay, butlers)
    assert butler_client.get(_path(other)).status_code == 403
    assert occupancy_client.get(_path(other)).status_code == 403
    assert manager_client.get(_path({"id": 10**9})).status_code == 404
    assert _get(manager_client, other) == {"guests": [], "partial": False}
    own = _own(stay, butlers)
    ivanov_grant("stays.mine_res_edit")
    assert butler_client.get(_path(own)).status_code == 403


def test_direct_first_active_unique_and_minimal(stay, butlers, butler_client, manager_client):
    r = _own(stay, butlers, n=2)
    a, b = r["guests"]
    husband = _new(manager_client, a, kind="spouse", last="Супруг").json()["guest_id"]
    former = _new(manager_client, a, kind="partner", former=True).json()["guest_id"]
    _new(manager_client, former, last="Бывшаяветвь")
    child = _new(manager_client, a, last="Ребёнок").json()["guest_id"]
    grandchild = _new(manager_client, child, last="Внук").json()["guest_id"]
    colleague = make_guest(manager_client)["id"]
    other = make_guest(manager_client)["id"]
    for left, right, kind in [
        (a, b, "other"),
        (a, colleague, "colleague"),
        (b, colleague, "colleague"),
        (other, b, "other"),
        (b, grandchild, "assistant"),
    ]:
        assert _link(manager_client, left, right, kind).status_code == 200
    result = _get(butler_client, r)
    assert result["partial"] is False
    rows = result["guests"]
    assert len(rows) == 5
    assert all(set(row) == {"guest_id", "name", "label"} for row in rows)
    assert {row["guest_id"]: row["label"] for row in rows} == {
        husband: "муж",
        child: "сын",
        grandchild: "ассистент",
        colleague: "коллега",
        other: "другое",
    }
    assert next(row["name"] for row in rows if row["guest_id"] == husband) == "Супруг С."


def test_source_permissions_are_independent(stay, butlers, butler_client, manager_client, ivanov_grant):
    r = stay(82, 85, n_guests=2)
    a, b = r["guests"]
    _line(butlers["a"], r["first"], r["id"], guests=(a,))
    _line(butlers["b"], r["first"], r["id"], guests=(b,))
    own = _new(manager_client, a, "assistant").json()["guest_id"]
    _new(manager_client, b, "assistant")
    child = _new(manager_client, b).json()["guest_id"]
    grandson = _new(manager_client, child).json()["guest_id"]
    assert butler_client.get(f"{API}/guests/{b}").status_code == 403

    def ids():
        result = _get(butler_client, r)
        assert result["partial"] is False
        return {item["guest_id"] for item in result["guests"]}

    assert ids() == {own, child, grandson}
    ivanov_grant("stays.view")
    assert ids() == {own}
    ivanov_grant("stays.mine_guest_edit")
    assert ids() == {own}
    ivanov_grant("stays.mine")
    assert ids() == set()


@pytest.mark.parametrize(("adapter", "source"), [(SqlProfiles, "by_ids"), (SqlFamilyReader, "profiles")])
def test_source_disappeared(stay, butlers, butler_client, manager_client, monkeypatch, adapter, source):
    r = _own(stay, butlers)
    gid = r["guests"][0]
    child = _new(manager_client, gid).json()["guest_id"]

    original = getattr(adapter, source)

    def missing(self, ids):
        return [person for person in original(self, ids) if person.id != child]

    monkeypatch.setattr(adapter, source, missing)
    result = _get(butler_client, r)
    assert result["partial"] is True
    assert [item["guest_id"] for item in result["guests"]] == [child]


def test_query_count_does_not_grow(stay, butlers, butler_client, manager_client, sql_counter):
    counts = []
    for n in (1, 5, 10):
        r = _own(stay, butlers, 100 + n, 101 + n, n=n)
        for gid in r["guests"]:
            _new(manager_client, gid, "parent").raise_for_status()
        with sql_counter() as count:
            result = _get(butler_client, r)
        assert len(result["guests"]) == n
        counts.append(count["total"])
    assert counts[1:] == [counts[0]] * 2, counts


def test_full_family_depth_and_separate_trees(stay, butlers, butler_client, manager_client):
    r = _own(stay, butlers)
    root = r["guests"][0]
    last = root
    for _ in range(7):
        last = _new(manager_client, last, "partner").json()["guest_id"]
    view = butler_client.get(f"{API}/guests/{root}/family").json()
    expected = {row["person_id"] for row in view["kin"] if not row["via_former"]}
    assert expected
    assert {row["guest_id"] for row in _get(butler_client, r)["guests"]} == expected
