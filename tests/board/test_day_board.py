"""Шахматка, задача 15: табло дня — итоги, вкладки, статус сопровождения, no-show, уровни ПД."""
from __future__ import annotations

import datetime as dt

from tests.stays.helpers import API, create_res, make_category, make_guest, units_of

DAY = dt.date(2036, 1, 10)


def _iso(d):
    return d.isoformat()


def _setup(sup, mgr, DAY=DAY):
    """В день DAY: заезд в виллу (VIP), выезд, проживающий без батлера, номер без сопровождения."""
    villa = make_category(sup, n_units=3)
    room = make_category(sup, n_units=1, kind="room", escorted=False, weight=1)
    vip = make_guest(mgr, "ТаблоВип", special=True)
    out_g, stay_g, room_g = make_guest(mgr, "ТаблоВыезд"), make_guest(mgr, "ТаблоЖивёт"), make_guest(mgr, "ТаблоНомер")
    arr = create_res(mgr, villa, _iso(DAY), _iso(DAY + dt.timedelta(days=3)), [(vip["id"], "main", None, None)],
                     early=True, logistics=[{"kind": "transfer", "date": _iso(DAY), "time": "07:40", "description": "SVO"}])
    dep = create_res(mgr, villa, _iso(DAY - dt.timedelta(days=2)), _iso(DAY), [(out_g["id"], "main", None, None)])
    stay = create_res(mgr, villa, _iso(DAY - dt.timedelta(days=1)), _iso(DAY + dt.timedelta(days=2)),
                      [(stay_g["id"], "main", None, None)])
    room_r = create_res(mgr, room, _iso(DAY), _iso(DAY + dt.timedelta(days=1)), [(room_g["id"], "main", None, None)])
    return {"arr": arr, "dep": dep, "stay": stay, "room": room_r, "villa": villa}


def _row(rows, rid):
    return next(r for r in rows if r["reservation_id"] == rid)


def test_day_board_without_date_uses_property_date(manager_client, monkeypatch):
    from app.core.time import TZ

    midnight = dt.datetime(2026, 11, 26, 0, 10, tzinfo=TZ)
    monkeypatch.setattr("app.core.time.local_now", lambda: midnight)
    response = manager_client.get(f"{API}/day")
    assert response.status_code == 200, response.text
    assert response.json()["date"] == "2026-11-26"
    assert manager_client.get(f"{API}/day", params={"date": "2026-11-25"}).json()["date"] == "2026-11-25"


def test_day_board_totals_special(manager_role_client, manager_client):
    s = _setup(manager_role_client, manager_client)
    b = manager_client.get(f"{API}/day", params={"date": _iso(DAY)}).json()
    t = b["totals"]
    assert (t["arrivals"], t["departures"], t["in_house"]) == (2, 1, 3)
    assert (t["uncovered"], t["not_required"], t["special"], t["no_show"]) == (2, 1, 1, 0)
    assert "vip" not in t and "vvip" not in t           # итоги по «Особым гостям», а не по уровню
    arr = _row(b["arrivals"], s["arr"]["id"])
    assert arr["time"] == "РЗ" and arr["cover_status"] == "uncovered" and arr["guests"][0]["special"] is True
    assert arr["details"]["logistics"][0]["time"] == "07:40"
    assert _row(b["arrivals"], s["room"]["id"])["cover_status"] == "not_required"
    assert {r["reservation_id"] for r in b["attention"]} == {s["arr"]["id"], s["stay"]["id"]}


def test_day_board_no_show_group(manager_role_client, manager_client, today):
    cat = make_category(manager_role_client)
    d = DAY + dt.timedelta(days=20)
    r = create_res(manager_client, cat, _iso(d), _iso(d + dt.timedelta(days=2)), [(make_guest(manager_client)["id"], "main", None, None)])
    today(_iso(d))
    manager_client.post(f"{API}/reservations/{r['id']}/status", json={"status": "no_show", "version": r["version"]})
    b = manager_client.get(f"{API}/day", params={"date": _iso(d)}).json()
    assert [x["reservation_id"] for x in b["no_show"]] == [r["id"]] and b["totals"]["no_show"] == 1
    assert all(x["reservation_id"] != r["id"] for x in b["arrivals"])


def test_day_board_covered_and_replacement(manager_role_client, manager_client, butlers, db):
    from sqlalchemy import select

    from app.modules.timesheet.application.catalog import TabelDay
    a = butlers["a"]
    day = butlers["days"][11]
    cat = make_category(manager_role_client)
    g = make_guest(manager_client, "ТаблоВедёт")
    r = create_res(manager_client, cat, _iso(day), _iso(day + dt.timedelta(days=1)), [(g["id"], "main", None, None)])
    manager_client.put(f"{API}/coverage/day", json={"day": _iso(day), "reservation_id": r["id"], "employee_id": a})
    row = _row(manager_client.get(f"{API}/day", params={"date": _iso(day)}).json()["in_house"], r["id"])
    assert row["cover_status"] == "covered" and row["covered"][0]["employee_id"] == a
    tabel = db.scalar(select(TabelDay).where(TabelDay.employee_id == a, TabelDay.date == day))
    old = tabel.code
    try:
        tabel.code = "Б"
        db.commit()
        row = _row(manager_client.get(f"{API}/day", params={"date": _iso(day)}).json()["in_house"], r["id"])
        assert row["cover_status"] == "replacement" and isinstance(row["candidates"], list)
    finally:
        tabel.code = old
        db.commit()


def test_day_board_occupancy_level(occupancy_client, manager_role_client, manager_client):
    day = DAY + dt.timedelta(days=40)
    _setup(manager_role_client, manager_client, day)
    r = occupancy_client.get(f"{API}/day", params={"date": _iso(day)})
    assert r.status_code == 200
    for word in ("ТаблоВип", "ТаблоВыезд", "ТаблоЖивёт", "SVO"):
        assert word not in r.text
    row = r.json()["arrivals"][0]
    assert not {"guests", "details", "cover_status", "covered", "candidates", "number"} & set(row)


def test_day_board_filters(manager_role_client, manager_client):
    day = DAY + dt.timedelta(days=60)
    s = _setup(manager_role_client, manager_client, day)
    b = manager_client.get(f"{API}/day", params={"date": _iso(day), "escorted_only": 1, "special": 1}).json()
    assert [r["reservation_id"] for r in b["arrivals"]] == [s["arr"]["id"]]
    b = manager_client.get(f"{API}/day", params={"date": _iso(day), "q": "табложивёт"}).json()
    assert [r["reservation_id"] for r in b["in_house"]] == [s["stay"]["id"]]


def test_day_board_status_reasons(manager_role_client, manager_client, db):
    """Статус сопровождения несёт причины (§4.1): категория; без правил — пусто; отказ при
    действующих правилах — «declined» с причиной «гость отказался»."""
    from app.modules.stays.adapters.orm import Reservation
    day = DAY + dt.timedelta(days=80)
    s = _setup(manager_role_client, manager_client, day)
    b = manager_client.get(f"{API}/day", params={"date": _iso(day)}).json()
    arr, room = _row(b["arrivals"], s["arr"]["id"]), _row(b["arrivals"], s["room"]["id"])
    assert (arr["cover_status"], arr["escort_reasons"]) == ("uncovered", [f"категория {s['villa']['code']}",
                                                                          "◆ Особый гость ТаблоВип"])
    assert room["cover_status"] == "not_required" and room["escort_reasons"] == []
    row = db.get(Reservation, s["stay"]["id"])
    row.escort_mode = "declined"
    db.commit()
    try:
        b = manager_client.get(f"{API}/day", params={"date": _iso(day)}).json()
        got = _row(b["in_house"], s["stay"]["id"])
        assert (got["cover_status"], got["escort_reasons"]) == ("declined", ["гость отказался"])
        assert b["totals"]["declined"] == 1
    finally:
        row.escort_mode = "rules"
        db.commit()


def test_day_board_query_budget(manager_client, big_fund, sql_counter):
    with sql_counter() as c:
        r = manager_client.get(f"{API}/day", params={"date": "2029-06-15"})
    assert r.status_code == 200 and r.json()["totals"]["in_house"] > 20
    assert c["total"] <= 31, sorted(c["by_statement"].items(), key=lambda x: -x[1])[:3]


def test_day_board_ooo_and_overbook_attention(manager_role_client, manager_client, occupancy_client):
    """Часть 2 §6: OOO, начинающиеся и заканчивающиеся в этот день, и овербукинг — в «Требуют
    внимания»; OOO вне этого дня — нет; уровень «занятость» видит OOO и овербукинг без данных гостей."""
    day = dt.date(2047, 2, 10)
    cat = make_category(manager_role_client, n_units=1)
    u = cat["units"][0]["id"]
    one = make_category(manager_role_client, n_units=2)
    a, b = (x["id"] for x in one["units"])
    mk = lambda uid, s, e, why, **kw: manager_client.post(f"{API}/ooo", json={  # noqa: E731
        "unit_id": uid, "start": _iso(s), "end": _iso(e), "reason": why, **kw})
    assert mk(a, day, day + dt.timedelta(days=3), "Начало").status_code == 200
    assert mk(b, day - dt.timedelta(days=3), day, "Конец").status_code == 200
    assert mk(u, day - dt.timedelta(days=5), day - dt.timedelta(days=4), "Давно").status_code == 200
    # овербукинг: единственный объект категории — в OOO на дни проживания
    assert mk(u, day + dt.timedelta(days=1), day + dt.timedelta(days=5), "Ремонт").status_code == 200
    g = make_guest(manager_client, "ТаблоОвер")
    over = create_res(manager_client, cat, _iso(day + dt.timedelta(days=2)), _iso(day + dt.timedelta(days=4)),
                      [(g["id"], "main", None, None)])
    assert units_of(over) == [None]
    b1 = manager_client.get(f"{API}/day", params={"date": _iso(day)}).json()
    oo = [x for x in b1["attention"] if x.get("kind") == "ooo"]
    assert sorted((x["title"], x["events"]) for x in oo) == [("Конец", ["ends"]), ("Начало", ["starts"])]
    assert all(x["unit"] and x["start"] and x["end"] for x in oo)
    assert all(x.get("kind") == "ooo" for x in b1["attention"])      # овербукинга в этот день нет
    b2 = manager_client.get(f"{API}/day", params={"date": _iso(day + dt.timedelta(days=2))}).json()
    assert [x["reservation_id"] for x in b2["attention"] if x.get("kind") != "ooo"] == [over["id"]]
    assert next(x for x in b2["in_house"] if x["reservation_id"] == over["id"])["overbooked"] is True
    # уровень «занятость»: OOO видны всем — те же записи; овербукинг —
    # строки и счётчик без данных гостей
    o1 = occupancy_client.get(f"{API}/day", params={"date": _iso(day)}).json()
    assert o1["attention"] == b1["attention"]
    r2 = occupancy_client.get(f"{API}/day", params={"date": _iso(day + dt.timedelta(days=2))})
    o2 = r2.json()
    assert [x["reservation_id"] for x in o2["attention"] if x.get("kind") != "ooo"] == [over["id"]]
    row = next(x for x in o2["attention"] if x.get("kind") != "ooo")
    assert row["overbooked"] is True
    assert not {"guests", "details", "cover_status", "covered", "candidates", "number"} & set(row)
    assert "ТаблоОвер" not in r2.text
    assert o2["totals"]["overbooked"] == b2["totals"]["overbooked"] == 1 and b1["totals"]["overbooked"] == 0


def test_day_details_by_level_and_date(manager_role_client, manager_client, names_client, occupancy_client, sql_counter):
    """Скрытые подробности не выбираются из БД. Без даты трансфер виден и в день выезда."""
    day = dt.date(2048, 5, 15)
    tomorrow = day + dt.timedelta(days=1)
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client, "ТаблоЛогистика")
    res = create_res(manager_client, cat, _iso(day), _iso(tomorrow), [(guest["id"], "main", None, None)],
                     logistics=[{"date": _iso(day), "time": "16:30"}, {"time": "13:00"},
                                {"date": _iso(tomorrow), "time": "09:00"}],
                     companions=[{"kind": "pet", "description": "Корги"}])

    def read(client, date, section, level):
        with sql_counter() as sql:
            response = client.get(f"{API}/day", params={"date": _iso(date)})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["visibility"] == level
        for table in ("stays_logistics", "stays_companions"):
            reads = sum(n for stmt, n in sql["by_statement"].items() if table in stmt)
            assert reads == (1 if level == "full" else 0)
        return _row(body[section], res["id"])

    for date, section, expected in ((day, "arrivals", ["13:00", "16:30"]), (tomorrow, "departures", ["09:00", "13:00"])):
        details = read(manager_client, date, section, "full")["details"]
        assert [entry["time"] for entry in details["logistics"]] == expected
        assert details["companions"] == [{"kind": "pet", "description": "Корги"}]
        names = read(names_client, date, section, "names")
        assert names["number"] == res["number"] and "details" not in names
        occupancy = read(occupancy_client, date, section, "occupancy")
        assert not {"guests", "number", "details"} & occupancy.keys()
