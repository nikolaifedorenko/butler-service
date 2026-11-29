"""Фильтры видов по дереву, категориям, видам и флагам (спецификация stays-fund-versions §6, §7):
«или» внутри измерения, «и» между ними, флаги — все; каждый день — по фонду этого дня; дни
«нет в фонде» / «вне фильтра», смена обозначения и категории, загрузка строки; табло дня;
бюджет SQL месяца; прежние параметры — 422; поиск и VIP для уровня occupancy не применяются."""
from __future__ import annotations

from tests.stays.helpers import (
    API,
    FundDraft,
    create_res,
    kind_id,
    make_category,
    make_code,
    make_guest,
    set_guest,
    uniq,
)

MONTH = {"first": "2036-11-01", "last": "2036-11-30"}


def _version(setup, valid_from: str, *edits) -> None:
    """Опубликовать версию фонда с даты: edits — (метод, путь, тело) правок черновика."""
    r = setup.post(f"{API}/fund/draft", json={"valid_from": valid_from})
    assert r.status_code == 200, r.text
    draft_id = r.json()["id"]
    rev = r.json()["rev"]
    for method, path, body in edits:
        if method == "DELETE":
            resp = setup.delete(f"{API}/fund/draft/{path}", params={"draft_id": draft_id, "rev": rev})
        else:
            resp = setup.request(method, f"{API}/fund/draft/{path}", json={"draft_id": draft_id, "rev": rev, **body})
        assert resp.status_code == 200, resp.text
        rev = resp.json()["rev"]
    resp = setup.post(f"{API}/fund/draft/publish", json={"draft_id": draft_id, "rev": rev})
    assert resp.status_code == 200, resp.text


def _groups(setup, *titles: str) -> list[int]:
    d = FundDraft(setup)
    ids = [d.call("POST", "groups", title=t + uniq())["id"] for t in titles]
    d.publish()
    return ids


def _flag(setup) -> int:
    r = setup.post(f"{API}/fund/flags", json={"title": "Флаг" + uniq()})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _set_flag(setup, flag: int, unit_ids: list[int]) -> None:
    d = FundDraft(setup)
    d.call("PUT", "flags", flag_id=flag, unit_ids=unit_ids, value=True)
    d.publish()


def _ids(cat: dict, *idx: int) -> set[int]:
    return {cat["units"][i]["id"] for i in idx}


def _board(c, **params) -> dict:
    r = c.get(f"{API}/board/units", params={**MONTH, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _rows(c, **params) -> dict[int, dict]:
    return {u["unit_id"]: u for u in _board(c, **params)["units"]}


def test_or_within_dimension_and_between(manager_role_client, manager_client):
    corp, villas = _groups(manager_role_client, "Корпус", "Виллы")
    rooms = make_category(manager_role_client, n_units=2, kind="room", group_id=corp)
    vil = make_category(manager_role_client, n_units=2, kind="villa", group_id=villas)
    sea = _flag(manager_role_client)
    _set_flag(manager_role_client, sea, [vil["units"][0]["id"], rooms["units"][0]["id"]])
    # узлы — «или»: «Корпус» + «Виллы» → оба
    assert set(_rows(manager_client, group_ids=[corp, villas])) == _ids(rooms, 0, 1) | _ids(vil, 0, 1)
    # «Виллы» и флаг → только виллы с флагом
    assert set(_rows(manager_client, group_ids=[villas], flag_ids=[sea])) == _ids(vil, 0)
    # категории — «или», вид — «и» с узлами
    assert set(_rows(manager_client, category_ids=[rooms["id"], vil["id"]])) == _ids(rooms, 0, 1) | _ids(vil, 0, 1)
    assert set(_rows(manager_client, group_ids=[corp, villas], kind_ids=[kind_id("villa")])) == _ids(vil, 0, 1)
    assert set(_rows(manager_client, group_ids=[corp], kind_ids=[kind_id("villa"), kind_id("room")])) == _ids(rooms, 0, 1)
    row = _rows(manager_client, group_ids=[villas])[vil["units"][0]["id"]]
    assert row["flags"] == [sea] and row["group_path"] == [villas] and row["off"] == []
    assert row["category_id"] == vil["id"] and row["label"] == vil["units"][0]["label"]


def test_flags_are_and(manager_role_client, manager_client):
    cat = make_category(manager_role_client, n_units=3)
    f1, f2 = _flag(manager_role_client), _flag(manager_role_client)
    _set_flag(manager_role_client, f1, [u["id"] for u in cat["units"][:2]])
    _set_flag(manager_role_client, f2, [cat["units"][0]["id"]])
    assert set(_rows(manager_client, category_ids=[cat["id"]], flag_ids=[f1, f2])) == _ids(cat, 0)
    assert set(_rows(manager_client, category_ids=[cat["id"]], flag_ids=[f1])) == _ids(cat, 0, 1)


def test_flag_filter_respects_version_day(manager_role_client, manager_client, today):
    """Флаг с 15.11: объект в шахматке есть, полоса и «занято» до 15.11 не скрыты — строка просто
    вне фильтра в дни до версии; «Загрузка» считает объект в фильтре только с 15.11."""
    today("2036-11-01")
    cat = make_category(manager_role_client, n_units=1)
    uid = cat["units"][0]["id"]
    sea = _flag(manager_role_client)
    r = create_res(manager_client, cat, "2036-11-05", "2036-11-20")
    _version(manager_role_client, "2036-11-15", ("PUT", "flags", {"flag_id": sea, "unit_ids": [uid], "value": True}))
    body = _board(manager_client, category_ids=[cat["id"]], flag_ids=[sea])
    row = next(u for u in body["units"] if u["unit_id"] == uid)
    assert row["off"] == [["2036-11-01", "2036-11-14", "filtered"]]
    assert row["flags"] == []                       # свойства строки — на первый день периода
    bars = [b for b in body["bars"] if b["reservation_id"] == r["id"]]
    assert [(b["unit_id"], b["start"], b["end"]) for b in bars] == [(uid, "2036-11-05", "2036-11-20")]
    occ = manager_client.get(f"{API}/occupancy", params={**MONTH, "category_ids": cat["id"],
                                                         "flag_ids": sea}).json()
    days = dict(zip(occ["days"], occ["total"]["days"], strict=True))
    assert (days["2036-11-10"]["total"], days["2036-11-10"]["living"]) == (0, 0)
    assert (days["2036-11-16"]["total"], days["2036-11-16"]["living"]) == (1, 1)


def test_absent_days_marked(manager_role_client, manager_client, today):
    today("2036-11-01")
    cat = make_category(manager_role_client, n_units=2)
    gone = cat["units"][1]["id"]
    _version(manager_role_client, "2036-11-15", ("DELETE", f"units/{gone}", {}),
             ("POST", "units", {"label": cat["code"] + "-new", "category_id": cat["id"]}))
    rows = _rows(manager_client, category_ids=[cat["id"]])
    assert rows[gone]["off"] == [["2036-11-15", "2036-11-30", "absent"]]
    assert rows[cat["units"][0]["id"]]["off"] == []
    new = next(u for u in rows.values() if u["label"] == cat["code"] + "-new")
    assert new["off"] == [["2036-11-01", "2036-11-14", "absent"]]
    assert new["labels"] == [{"from": "2036-11-15", "label": cat["code"] + "-new"}]
    # в фонде, но вне фильтра — «filtered», дальше — «absent»
    sea = _flag(manager_role_client)
    _version(manager_role_client, "2036-11-20",
             ("PUT", "flags", {"flag_id": sea, "unit_ids": [new["unit_id"]], "value": True}))
    row = _rows(manager_client, category_ids=[cat["id"]], flag_ids=[sea])[new["unit_id"]]
    assert row["off"] == [["2036-11-01", "2036-11-14", "absent"], ["2036-11-15", "2036-11-19", "filtered"]]


def test_label_change_listed(manager_role_client, manager_client, today):
    today("2036-11-01")
    cat = make_category(manager_role_client, n_units=1)
    second = make_category(manager_role_client, n_units=1)
    u = cat["units"][0]
    _version(manager_role_client, "2036-11-15",
             ("PUT", f"units/{u['id']}", {"label": u["label"] + "-н", "category_id": second["id"]}))
    row = _rows(manager_client, category_ids=[cat["id"], second["id"]])[u["id"]]
    assert row["label"] == u["label"] and row["category_id"] == cat["id"]
    assert row["labels"] == [{"from": "2036-11-01", "label": u["label"]},
                             {"from": "2036-11-15", "label": u["label"] + "-н"}]
    assert row["categories"] == [{"from": "2036-11-01", "category_id": cat["id"], "code": cat["code"]},
                                 {"from": "2036-11-15", "category_id": second["id"], "code": second["code"]}]
    # фильтр по второй категории: строка есть, дни до 15.11 — вне фильтра
    only = _rows(manager_client, category_ids=[second["id"]])[u["id"]]
    assert only["off"] == [["2036-11-01", "2036-11-14", "filtered"]]


def test_historical_category_code_rename(manager_role_client, manager_client, today):
    today("2036-11-01")
    draft = FundDraft(manager_role_client)
    fields = {"title": "Историческая категория", "kind_id": kind_id("villa"), "weight": 1}
    cid = draft.call("POST", "categories", code="OLD", **fields)["id"]
    uid = draft.call("POST", "units", label="Исторический объект", category_id=cid)["id"]
    draft.publish()
    _version(manager_role_client, "2036-11-15", ("PUT", f"categories/{cid}", {**fields, "code": "NEW"}))
    today("2036-12-01")
    row = _rows(manager_client, category_ids=[cid])[uid]
    assert row["category"] == "OLD"
    assert row["categories"] == [{"from": "2036-11-01", "category_id": cid, "code": "OLD"},
                                 {"from": "2036-11-15", "category_id": cid, "code": "NEW"}]


def test_load_metric(manager_role_client, manager_client, today):
    """Загрузка строки = занятые ночи / ночи в фонде за период: объект в фонде 20 ночей
    (выведен с 21.11), занят 5 → 0.25; пустой объект — 0."""
    today("2036-11-01")
    cat = make_category(manager_role_client, n_units=2)
    a, b = (u["id"] for u in cat["units"])
    create_res(manager_client, cat, "2036-11-03", "2036-11-08", pins={0: a})
    _version(manager_role_client, "2036-11-21", ("DELETE", f"units/{a}", {}))
    rows = _rows(manager_client, category_ids=[cat["id"]])
    assert rows[a]["load"] == 0.25
    assert rows[b]["load"] == 0.0


def test_day_board_filters_by_group_and_flags(manager_role_client, manager_client):
    corp, villas = _groups(manager_role_client, "Корпус", "Виллы")
    rooms = make_category(manager_role_client, n_units=1, kind="room", group_id=corp)
    vil = make_category(manager_role_client, n_units=2, kind="villa", group_id=villas)
    sea = _flag(manager_role_client)
    _set_flag(manager_role_client, sea, [vil["units"][0]["id"]])
    day = "2036-12-05"
    rr = create_res(manager_client, rooms, day, "2036-12-08")
    v1 = create_res(manager_client, vil, day, "2036-12-08", pins={0: vil["units"][0]["id"]})
    v2 = create_res(manager_client, vil, day, "2036-12-08", pins={0: vil["units"][1]["id"]})

    def arrivals(**params) -> set[int]:
        r = manager_client.get(f"{API}/day", params={"date": day, **params})
        assert r.status_code == 200, r.text
        return {x["reservation_id"] for x in r.json()["arrivals"]}
    assert arrivals(group_ids=[corp, villas]) == {rr["id"], v1["id"], v2["id"]}
    assert arrivals(group_ids=[villas]) == {v1["id"], v2["id"]}
    assert arrivals(group_ids=[villas], flag_ids=[sea]) == {v1["id"]}
    assert arrivals(category_ids=[rooms["id"]]) == {rr["id"]}
    assert arrivals(group_ids=[corp, villas], kind_ids=[kind_id("room")]) == {rr["id"]}


def test_month_query_budget_440_units(manager_client, big_fund, sql_counter):
    """31 день × 440 объектов с фильтрами по дням — бюджет ≤ 30 запросов (§6)."""
    params = {"first": "2029-06-01", "last": "2029-07-01", "kind_ids": [kind_id("room")], "flag_ids": []}
    with sql_counter() as c:
        r = manager_client.get(f"{API}/board/units", params=params)
    assert r.status_code == 200
    body = r.json()
    assert len(body["days"]) == 31 and len(body["units"]) >= 440 and len(body["bars"]) >= 300
    assert any(u["load"] > 0 for u in body["units"])
    assert c["total"] <= 30, sorted(c["by_statement"].items(), key=lambda x: -x[1])[:3]
    with sql_counter() as c:
        r = manager_client.get(f"{API}/occupancy", params=params)
    assert r.status_code == 200
    assert c["total"] <= 30, sorted(c["by_statement"].items(), key=lambda x: -x[1])[:3]


def test_removed_params_422(manager_client):
    base = {"first": "2036-11-01", "last": "2036-11-02"}
    for path, extra in (("/board/units", base), ("/occupancy", base), ("/day", {"date": "2036-11-01"})):
        for old in ("building", "category_id", "kind", "kinds"):
            r = manager_client.get(f"{API}{path}", params={**extra, old: "1"})
            assert r.status_code == 422, (path, old, r.text)


def test_occupancy_level_ignores_special_codes_and_search(manager_role_client, manager_client, occupancy_client):
    """C1: поиск, «Особый гость» и VIP-код опираются на данные гостей — уровню occupancy они не
    применяются ни на шахматке, ни на табло дня (иначе по числу полос подбиралась бы фамилия)."""
    cat, code = make_category(manager_role_client, n_units=2), make_code(manager_role_client)
    g = make_guest(manager_client, "Скрытный" + uniq())
    set_guest(g["id"], special=True, vip_code_id=code["id"])
    day = "2036-12-10"
    create_res(manager_client, cat, day, "2036-12-12", [(g["id"], "main", None, None)])
    create_res(manager_client, cat, day, "2036-12-12")
    win = {"first": day, "last": "2036-12-12", "category_ids": cat["id"]}
    for params in ({"special": 1}, {"vip_code_ids": code["id"]}, {"q": g["last_name"]}, {"q": "нет-такого"}):
        assert len(occupancy_client.get(f"{API}/board/units", params={**win, **params}).json()["bars"]) == 2
        arr = occupancy_client.get(f"{API}/day", params={"date": day, "category_ids": cat["id"], **params}).json()
        assert len(arr["arrivals"]) == 2, params
    assert len(manager_client.get(f"{API}/board/units", params={**win, "special": 1}).json()["bars"]) == 1


def test_filter_special_and_codes(manager_role_client, manager_client):
    """«◆ Особый гость» и «VIP-код» — на шахматке, табло дня и в «Бронях»; полоса несёт ◆ и код."""
    cat = make_category(manager_role_client, n_units=3)
    x, y = make_code(manager_role_client), make_code(manager_role_client)
    sp, cx, cy = (make_guest(manager_client) for _ in range(3))
    set_guest(sp["id"], special=True)
    set_guest(cx["id"], vip_code_id=x["id"])
    set_guest(cy["id"], vip_code_id=y["id"])
    day, co = "2036-12-20", "2036-12-22"
    r_sp, r_x, r_y = (create_res(manager_client, cat, day, co, [(g["id"], "main", None, None)]) for g in (sp, cx, cy))
    win = {"first": day, "last": "2036-12-21", "category_ids": cat["id"]}

    def bars(**p):
        r = manager_client.get(f"{API}/board/units", params={**win, **p})
        assert r.status_code == 200, r.text
        return {b["reservation_id"]: b for b in r.json()["bars"]}

    every = bars()
    assert every[r_sp["id"]]["special"] is True and every[r_sp["id"]]["vip_code"] == ""
    assert every[r_x["id"]]["special"] is False and every[r_x["id"]]["vip_code"] == x["code"]
    assert "level" not in every[r_x["id"]]
    assert set(bars(special=1)) == {r_sp["id"]}
    assert set(bars(vip_code_ids=[x["id"]])) == {r_x["id"]}
    assert set(bars(vip_code_ids=[x["id"], y["id"]])) == {r_x["id"], r_y["id"]}
    assert bars(special=1, vip_code_ids=[x["id"]]) == {}

    def arrivals(**p):
        r = manager_client.get(f"{API}/day", params={"date": day, "category_ids": cat["id"], **p})
        assert r.status_code == 200, r.text
        return {a["reservation_id"]: a for a in r.json()["arrivals"]}

    assert set(arrivals(special=1)) == {r_sp["id"]}
    assert set(arrivals(vip_code_ids=[y["id"]])) == {r_y["id"]}
    got = arrivals()
    assert got[r_sp["id"]]["guests"][0]["special"] is True and got[r_x["id"]]["vip_code"] == x["code"]

    def numbers(**p):
        r = manager_client.get(f"{API}/bookings", params={**win, **p})
        assert r.status_code == 200, r.text
        return {row["number"]: row for row in r.json()["rows"]}

    assert set(numbers(special=1)) == {r_sp["number"]}
    assert set(numbers(vip_code_ids=[x["id"]])) == {r_x["number"]}
    rows = numbers()
    assert rows[r_sp["number"]]["special"] is True and rows[r_x["number"]]["vip_code"] == x["code"]


def test_vip_param_422(manager_client):
    base = {"first": "2036-11-01", "last": "2036-11-02"}
    for path, extra in (("/board/units", base), ("/occupancy", base), ("/bookings", base),
                        ("/bookings/export", base), ("/day", {"date": "2036-11-01"})):
        r = manager_client.get(f"{API}{path}", params={**extra, "vip": "1"})
        assert r.status_code == 422, (path, r.text)


def test_units_escorted_filter_by_node(manager_role_client, manager_client):
    """«С сопровождением» на шахматке и в «Загрузке» — по правилам объекта: категория без
    сопровождения в узле с сопровождением — в фильтре."""
    d = FundDraft(manager_role_client)
    node = d.call("POST", "groups", title="Винные" + uniq(), escorted=True)["id"]
    d.publish()
    wine = make_category(manager_role_client, n_units=1, escorted=False, group_id=node)
    plain = make_category(manager_role_client, n_units=1, escorted=False)
    win = {"first": "2036-12-01", "last": "2036-12-02", "category_ids": [wine["id"], plain["id"]]}
    r = manager_client.get(f"{API}/board/units", params={**win, "escorted": 1})
    assert r.status_code == 200, r.text
    assert [u["unit_id"] for u in r.json()["units"]] == [wine["units"][0]["id"]]
    def total(**p):
        return manager_client.get(f"{API}/occupancy", params={**win, **p}).json()["total"]["days"][0]["total"]
    assert (total(), total(escorted=1)) == (2, 1)
