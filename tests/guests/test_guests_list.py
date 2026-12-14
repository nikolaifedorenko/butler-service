"""Вкладка «Гости» (addendum §3): список с поиском, фильтрами и сортировкой, видимость телефона,
история проживаний и объединение дублей (переносы, общая бронь, семейные связи, предпросмотр)."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import event, select

from app.core.audit import AuditLog
from app.core.time import local_date
from app.modules.stays.adapters.guest_directory import SqlGuestDirectory
from tests.stays.helpers import API, create_res, make_category, make_code
from tests.stays.helpers import uniq as _uniq


def uniq() -> str:
    """Метка поиска по ФИО. hex из одних цифр (~6 % случаев) search_query принимает за телефон
    и меняет ведущую «8» на «7» — имя не находится. Буква в начале держит поиск текстовым."""
    return "Z" + _uniq()


LIST = f"{API}/guests/list"
MERGE = f"{API}/guests/merge"


def _guest(c, last: str, **kw) -> dict:
    r = c.post(f"{API}/guests", json={"last_name": last, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _list(c, **params) -> dict:
    r = c.get(LIST, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _ids(c, **params) -> list[int]:
    return [row["id"] for row in _list(c, **params)["rows"]]


def _phone() -> tuple[str, str, str]:
    """Уникальный телефон (база общая на тесты): ввод, отображение, цифры E.164."""
    n = f"{uuid.uuid4().int % 10**7:07d}"
    return f"8 916 {n}", f"+7 916 {n[:3]}-{n[3:5]}-{n[5:]}", f"7916{n}"


def _birth_in(days: int, years: int = 30) -> str:
    d = local_date() + dt.timedelta(days=days)
    try:
        return d.replace(year=d.year - years).isoformat()
    except ValueError:                      # 29 февраля — в невисокосный год ровно не попасть
        return (d - dt.timedelta(days=1)).replace(year=d.year - years).isoformat()


def test_guests_list_search_filters_sort(manager_role_client, manager_client):
    u = uniq()
    cat = make_category(manager_role_client, n_units=3)
    typed, shown, _ = _phone()
    code = make_code(manager_role_client)
    a = _guest(manager_client, f"Альфа{u}", first_name="Анна", special=True, vip_code_id=code["id"], phone=typed,
               birth_date=_birth_in(5))
    b = _guest(manager_client, f"Бета{u}", first_name="Борис", birth_date=_birth_in(40))
    c = _guest(manager_client, f"Гамма{u}", first_name="Вера", special=True)
    r1 = create_res(manager_client, cat, "2041-03-01", "2041-03-04", [(a["id"], "main", None, None)])
    create_res(manager_client, cat, "2041-05-10", "2041-05-12", [(a["id"], "main", None, None)])
    create_res(manager_client, cat, "2041-04-01", "2041-04-03", [(b["id"], "main", None, None)])
    cancelled = create_res(manager_client, cat, "2041-06-01", "2041-06-03", [(c["id"], "main", None, None)])
    r = manager_client.post(f"{API}/reservations/{cancelled['id']}/status",
                            json={"status": "cancelled", "version": cancelled["version"]})
    assert r.status_code == 200, r.text

    body = _list(manager_client, q=u)
    assert body["total"] == 3
    rows = {row["id"]: row for row in body["rows"]}
    assert rows[a["id"]] == {"id": a["id"], "name": f"Альфа{u} Анна", "special": True,
                             "vip_code": code["code"], "vip_code_archived": False, "gender": "", "phone": shown, "last_stay": "2041-05-10", "stays": 2}
    assert (rows[c["id"]]["stays"], rows[c["id"]]["last_stay"]) == (0, None)      # отменённая — не проживание
    # поиск по фамилии, по телефону (8 → 7), по номеру брони
    assert _ids(manager_client, q=f"бета{u}") == [b["id"]]
    assert _ids(manager_client, q=typed) == [a["id"]]
    assert _ids(manager_client, q=r1["number"].lower()) == [a["id"]]
    # фильтры: «Особые», код, «был в периоде», «день рождения в ближайшие 30 дней»
    assert sorted(_ids(manager_client, q=u, special=True)) == sorted([a["id"], c["id"]])
    assert _ids(manager_client, q=u, vip_code_id=code["id"]) == [a["id"]]
    assert _ids(manager_client, q=u, special=True, vip_code_id=code["id"]) == [a["id"]]
    assert _ids(manager_client, q=u, stayed_from="2041-04-02", stayed_to="2041-04-30") == [b["id"]]
    assert _ids(manager_client, q=u, stayed_from="2041-03-04", stayed_to="2041-03-31") == []   # день выезда — не ночь
    assert _ids(manager_client, q=u, stayed_from="2041-05-11") == [a["id"]]
    assert _ids(manager_client, q=u, birthday_days=30) == [a["id"]]
    # сортировка по колонкам в обе стороны, вторичный ключ — имя
    assert _ids(manager_client, q=u) == [a["id"], b["id"], c["id"]]
    assert _ids(manager_client, q=u, sort="name", dir="desc") == [c["id"], b["id"], a["id"]]
    assert _ids(manager_client, q=u, sort="stays", dir="desc") == [a["id"], b["id"], c["id"]]
    assert _ids(manager_client, q=u, sort="last_stay") == [c["id"], b["id"], a["id"]]
    assert _ids(manager_client, q=u, sort="special") == [a["id"], c["id"], b["id"]]       # «Особые» первыми, затем код
    assert _ids(manager_client, q=u, sort="special", dir="desc") == [b["id"], c["id"], a["id"]]
    assert manager_client.get(LIST, params={"sort": "level"}).status_code == 422
    # страница: total — все, rows — срез; больше 200 за раз нельзя
    page = _list(manager_client, q=u, offset=1, limit=1)
    assert page["total"] == 3 and [x["id"] for x in page["rows"]] == [b["id"]]
    assert manager_client.get(LIST, params={"limit": 201}).status_code == 422
    assert manager_client.get(LIST, params={"stayed_from": "2041-05-01", "stayed_to": "2041-04-01"}).status_code == 422
    # история проживаний гостя
    stays = manager_client.get(f"{API}/guests/{a['id']}/stays")
    assert stays.status_code == 200 and [s["date_from"] for s in stays.json()] == ["2041-05-10", "2041-03-01"]


def test_guests_list_phone_only_full_level(manager_client, names_client, mgmt_client):
    """Справочник — только полный уровень (stays.guests): ему телефоны и фильтр по дню рождения,
    уровню «с фамилиями» — 403 на список и историю проживаний."""
    u = uniq()
    typed, shown, digits = _phone()
    g = _guest(manager_client, f"Телефонов{u}", phone=typed, birth_date=_birth_in(3))
    assert [row["phone"] for row in _list(mgmt_client, q=u)["rows"]] == [shown]
    assert _ids(mgmt_client, q=digits) == [g["id"]]
    assert _ids(mgmt_client, q=u, birthday_days=30) == [g["id"]]
    assert names_client.get(LIST, params={"q": u}).status_code == 403
    assert names_client.get(f"{API}/guests/{g['id']}/stays").status_code == 403
    assert mgmt_client.get(f"{API}/guests/{g['id']}/stays").status_code == 200


def test_guests_list_reads_only_the_requested_page_from_database(db):
    from app.core.db import engine
    from app.modules.guests.application.catalog import Guest
    from app.modules.stays.application.guests_list import GuestQuery, list_guests

    marker = uniq()
    twins = [Guest(last_name=f"Ёлкина{marker}", first_name="Анна", search_text=marker.lower()) for _ in range(32)]
    db.add_all(twins)
    db.flush()
    transferred_rows = []

    def count_rows(_conn, _cursor, _stmt, _params, _ctx, _many):
        transferred_rows.append(_cursor.rowcount)

    event.listen(engine, "after_cursor_execute", count_rows)
    try:
        result = list_guests(SqlGuestDirectory(db), GuestQuery(q=marker, dir="desc", offset=5, limit=2))
    finally:
        event.remove(engine, "after_cursor_execute", count_rows)

    assert result["total"] == 32
    assert [row["id"] for row in result["rows"]] == [twins[5].id, twins[6].id]
    assert sum(transferred_rows) <= 4, transferred_rows


def test_guests_list_counts_distinct_stays_and_searches_cancelled_booking_numbers(db):
    from app.modules.fund.application.catalog import Category
    from app.modules.guests.application.catalog import Guest
    from app.modules.stays.adapters.orm import Occupant, Reservation
    from app.modules.stays.application.guests_list import GuestQuery, list_guests

    marker = f"{uniq()}%_ΘΟΣ"
    guest = Guest(last_name="След даты проживания")
    decoy = Guest(last_name="Похожий номер", search_text=marker.replace("%_", "AA").lower())
    category_id = db.scalar(select(Category.id).limit(1))
    arrivals = [dt.date(2041, m, 1) for m in (1, 2, 3)]
    reservations = [
        Reservation(category_id=category_id, number=number, status=status,
                    check_in=arrive, check_out=arrive + dt.timedelta(days=4))
        for number, status, arrive in zip(("", "", marker), ("confirmed", "confirmed", "cancelled"),
                                          arrivals, strict=True)
    ]
    db.add_all([guest, decoy, *reservations])
    db.flush()
    db.add_all([
        Occupant(guest_id=guest.id, reservation_id=reservation.id,
                 date_from=reservation.check_in + dt.timedelta(days=i),
                 date_to=reservation.check_in + dt.timedelta(days=i + 1))
        for reservation, i in zip((*reservations, reservations[1]), (0, 0, 0, 1), strict=True)
    ])
    db.flush()

    result = list_guests(SqlGuestDirectory(db), GuestQuery(q=marker, stayed_to=arrivals[0], sort="stays"))
    assert result["total"] == 1
    row, = result["rows"]
    assert (row["id"], row["stays"], row["last_stay"]) == (guest.id, 2, "2041-02-02")
    assert list_guests(SqlGuestDirectory(db), GuestQuery(q=marker, stayed_from=arrivals[2])) == {"total": 0, "rows": []}
    assert list_guests(SqlGuestDirectory(db), GuestQuery(q=marker, offset=1)) == {"total": 1, "rows": []}
    assert list_guests(SqlGuestDirectory(db), GuestQuery(q=marker, offset=2**64)) == {"total": 1, "rows": []}
    assert list_guests(SqlGuestDirectory(db), GuestQuery(q=f"{marker}\x00")) == {"total": 0, "rows": []}


def test_guests_list_birthday_filter_on_leap_day_and_year_boundary(db, monkeypatch):
    from app.modules.guests.application.catalog import Guest
    from app.modules.stays.application import guests_list

    marker = uniq().lower()
    leap, new_year, plain = (
        Guest(last_name=f"{name} {marker}", search_text=marker, birth_date=birth)
        for name, birth in (("А", dt.date(2000, 2, 29)), ("Б", dt.date(2000, 1, 1)), ("В", None))
    )
    db.add_all((leap, new_year, plain))
    db.flush()

    def ids(today, days):
        monkeypatch.setattr(guests_list, "local_date", lambda: today)
        result = guests_list.list_guests(SqlGuestDirectory(db), guests_list.GuestQuery(q=marker, birthday_days=days))
        return [row["id"] for row in result["rows"]]

    assert ids(dt.date(2041, 2, 28), 0) == [leap.id]
    assert ids(dt.date(2040, 2, 28), 0) == []
    assert ids(dt.date(2040, 2, 28), 1) == [leap.id]
    assert ids(dt.date(2040, 12, 31), 1) == [new_year.id]
    assert ids(dt.date(2040, 12, 31), 366) == [leap.id, new_year.id]


def test_guests_tab_occupancy_403(occupancy_client, mgmt_client, manager_client):
    assert occupancy_client.get(LIST).status_code == 403
    a, b = _guest(manager_client, "Занятость" + uniq()), _guest(manager_client, "Занятость" + uniq())
    assert occupancy_client.post(MERGE, json={"keep_id": a["id"], "drop_id": b["id"]}).status_code == 403
    assert mgmt_client.post(MERGE, json={"keep_id": a["id"], "drop_id": b["id"]}).status_code == 403   # без stays.edit


def test_merge_guests_moves_everything(manager_role_client, manager_client, db):
    from app.modules.guests.application.catalog import Guest
    from app.modules.people.application.catalog import Employee
    from app.modules.stays.adapters.orm import CoverageGuest, CoverageLine, Occupant

    u = uniq()
    vip = make_code(manager_role_client)
    code = "m" + u.lower()
    assert manager_role_client.post(f"{API}/fields", json={"target": "guest", "code": code, "title": "Клуб",
                                                            "kind": "text", "searchable": True}).status_code == 200
    cat = make_category(manager_role_client, n_units=2)
    keep = _guest(manager_client, f"Оставить{u}", first_name="Иван", note="ключи у охраны",
                  preferences={"food": "без глютена"}, special_dates=[{"date": "2020-05-01", "what": "годовщина"}])
    typed, _, digits = _phone()
    drop = _guest(manager_client, f"Дубль{u}", first_name="Ваня", middle_name="Петрович", phone=typed,
                  gender="m", special=True, vip_code_id=vip["id"], note="любит тишину",
                  preferences={"food": "веган", "allergy": "орехи"}, fields={code: f"золото{u}"},
                  special_dates=[{"date": "2020-05-01", "what": "годовщина"}, {"date": "2020-09-09", "what": "др жены"}])
    friend = _guest(manager_client, f"Друг{u}")
    r = manager_client.post(f"{API}/guests/{drop['id']}/links", json={"guest_id": friend["id"], "kind": "colleague"})
    assert r.status_code == 200
    res = create_res(manager_client, cat, "2042-02-01", "2042-02-04", [(drop["id"], "main", None, None)])
    emp = db.scalar(select(Employee.id).limit(1))
    line = CoverageLine(day=dt.date(2042, 2, 1), employee_id=emp, reservation_id=res["id"])
    db.add(line)
    db.flush()
    db.add(CoverageGuest(coverage_id=line.id, guest_id=drop["id"]))
    db.commit()

    r = manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert r.status_code == 200, r.text
    moves = r.json()["moves"]
    assert moves["reservations"] == [{"id": res["id"], "number": res["number"], "shared": False}]
    assert moves["links"] == [{"guest_id": friend["id"], "name": f"Друг{u}", "kind": "colleague", "former": False,
                               "result": "moved"}]
    assert moves["preferences"] == ["allergy"] and moves["fields"] == [code] and moves["coverage"] == 1
    assert moves["special_dates"] == [{"date": "2020-09-09", "what": "др жены"}]
    assert set(moves["profile"]) == {"middle_name", "phone", "gender", "special", "vip_code_id", "note"}

    db.expire_all()
    assert db.get(Guest, drop["id"]) is None
    assert [o.guest_id for o in db.scalars(select(Occupant).where(Occupant.reservation_id == res["id"]))] == [keep["id"]]
    assert db.scalar(select(CoverageGuest.guest_id).where(CoverageGuest.coverage_id == line.id)) == keep["id"]
    card = manager_client.get(f"{API}/guests/{keep['id']}").json()
    assert (card["first_name"], card["middle_name"], card["phone"], card["gender"], card["special"],
            card["vip_code_id"]) == ("Иван", "Петрович", "+" + digits, "m", True, vip["id"])
    assert card["preferences"] == {"food": "без глютена", "allergy": "орехи"}         # своё побеждает
    assert card["fields"] == {code: f"золото{u}"}
    assert len(card["special_dates"]) == 2 and card["note"] == "ключи у охраны\nлюбит тишину"
    assert [(x["guest_id"], x["label"]) for x in card["links"]] == [(friend["id"], "коллега")]
    # поиск переиндексирован: телефон и поле с поиском дубля находят оставленного
    assert _ids(manager_client, q=digits) == [keep["id"]]
    assert _ids(manager_client, q=f"золото{u}") == [keep["id"]]
    a = db.scalars(select(AuditLog).where(AuditLog.action == "stays_guest_merge",
                                          AuditLog.target == f"guest:{keep['id']}")).one()
    payload = a.payload
    assert payload["drop_id"] == drop["id"]
    # в журнал — только то, что не перешло (значения keep победили), без перенесённых ПД
    assert payload["not_carried"] == {"last_name": f"Дубль{u}", "first_name": "Ваня", "preferences": {"food": "веган"}}
    assert payload["moves"]["reservations"][0]["id"] == res["id"]


def test_merge_guests_in_same_reservation(manager_role_client, manager_client):
    """Review Focus 1: оба — проживающие одной брони; бронь остаётся с одним гостем, без дубля
    и без ошибки уникальности, главный — там, где главным был любой из двух."""
    u = uniq()
    cat = make_category(manager_role_client, n_units=2)
    keep, drop, other = (_guest(manager_client, f"{n}{u}") for n in ("Оставить", "Дубль", "Другой"))
    res = create_res(manager_client, cat, "2042-03-01", "2042-03-06", [
        (drop["id"], "main", "2042-03-01", "2042-03-03"), (other["id"], "main", "2042-03-03", "2042-03-06"),
        (keep["id"], "guest", None, None)])
    simple = create_res(manager_client, cat, "2042-04-01", "2042-04-03", [
        (keep["id"], "main", None, None), (drop["id"], "guest", None, None)])
    r = manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert r.status_code == 200, r.text
    assert [x["shared"] for x in r.json()["moves"]["reservations"]] == [True, True]
    card = manager_client.get(f"{API}/reservations/{res['id']}").json()
    occ = sorted((o["guest_id"], o["role"], o["date_from"], o["date_to"]) for o in card["occupants"])
    assert occ == sorted([(keep["id"], "main", "2042-03-01", "2042-03-03"), (keep["id"], "guest", "2042-03-03", "2042-03-06"),
                          (other["id"], "main", "2042-03-03", "2042-03-06")])
    two = manager_client.get(f"{API}/reservations/{simple['id']}").json()
    assert [(o["guest_id"], o["role"]) for o in two["occupants"]] == [(keep["id"], "main")]
    # бронь после объединения сохраняется как есть: состав валиден, версия новая
    body = {k: card[k] for k in ("number", "check_in", "check_out", "category_id", "version")}
    body["occupants"] = [{k: o[k] for k in ("id", "guest_id", "role", "date_from", "date_to")} for o in card["occupants"]]
    assert card["version"] == res["version"] + 1
    put = manager_client.put(f"{API}/reservations/{res['id']}", json=body)
    assert put.status_code == 200, put.text


def test_merge_preview_equals_save(manager_role_client, manager_client, db):
    from app.modules.guests.application.catalog import Guest
    from app.modules.stays.adapters.orm import Occupant

    u = uniq()
    cat = make_category(manager_role_client, n_units=2)
    keep = _guest(manager_client, f"Оставить{u}")
    drop = _guest(manager_client, f"Дубль{u}", preferences={"habits": "ранний подъём"},
                  special_dates=[{"date": "2021-01-02", "what": "свадьба"}])
    child = _guest(manager_client, f"Ребёнок{u}")
    assert manager_client.post(f"{API}/guests/{drop['id']}/links",
                               json={"guest_id": child["id"], "kind": "parent"}).status_code == 200
    res = create_res(manager_client, cat, "2042-05-01", "2042-05-03", [(drop["id"], "main", None, None)])
    body = {"keep_id": keep["id"], "drop_id": drop["id"]}
    before = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1))
    pv = manager_client.post(MERGE, params={"preview": 1}, json=body)
    assert pv.status_code == 200, pv.text
    assert pv.json()["preview"] is True
    db.expire_all()
    assert db.get(Guest, drop["id"]) is not None                                      # ничего не сохранено
    assert db.scalar(select(Occupant.guest_id).where(Occupant.reservation_id == res["id"])) == drop["id"]
    assert db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) == before
    sv = manager_client.post(MERGE, json=body)
    assert sv.status_code == 200, sv.text
    assert sv.json()["preview"] is False
    assert pv.json()["moves"] == sv.json()["moves"]
    assert pv.json()["moves"]["links"][0]["result"] == "moved" and pv.json()["moves"]["preferences"] == ["habits"]


def test_merge_keeps_family_links_without_duplicates(manager_client, db):
    from app.modules.guests.application.catalog import Guest, GuestLink

    u = uniq()
    keep, drop, child, wife, mom = (_guest(manager_client, f"{n}{u}", gender=g) for n, g in
                                    (("Оставить", "m"), ("Дубль", "m"), ("Сын", "m"), ("Жена", "f"), ("Мать", "f")))

    def link(a, b, kind, former=False):
        r = manager_client.post(f"{API}/guests/{a['id']}/links", json={"guest_id": b["id"], "kind": kind, "former": former})
        assert r.status_code == 200, r.text

    link(keep, child, "parent")
    link(drop, child, "parent")                 # тот же ребёнок у обоих — после объединения одна связь
    link(drop, wife, "spouse")
    link(mom, drop, "parent")
    link(keep, drop, "relative")                # связь между самими объединяемыми — удаляется
    r = manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert r.status_code == 200, r.text
    assert sorted((x["name"], x["result"]) for x in r.json()["moves"]["links"]) == sorted(
        [(f"Сын{u}", "duplicate"), (f"Жена{u}", "moved"), (f"Мать{u}", "moved"), (f"Оставить{u}", "removed")])
    rows = db.scalars(select(GuestLink).where((GuestLink.guest_a_id == keep["id"]) | (GuestLink.guest_b_id == keep["id"]))).all()
    assert sorted((x.guest_a_id, x.guest_b_id, x.kind) for x in rows) == sorted(
        [(keep["id"], child["id"], "parent"), (keep["id"], wife["id"], "spouse"), (mom["id"], keep["id"], "parent")])
    fam = manager_client.get(f"{API}/guests/{child['id']}/family").json()
    kin = {k["person_id"]: k["title"] for k in fam["kin"]}
    assert kin[keep["id"]] == "отец" and kin[mom["id"]] == "бабушка" and kin.get(wife["id"]) != "мать"
    assert drop["id"] not in kin

    # нарушение семейного дерева — 409 с объяснением и без изменений
    a, b, wa, wb, kid = (_guest(manager_client, f"{n}{u}") for n in ("А", "Б", "ЖенаА", "ЖенаБ", "Внук"))
    link(a, wa, "spouse")
    link(b, wb, "spouse")
    r = manager_client.post(MERGE, json={"keep_id": a["id"], "drop_id": b["id"]})
    assert r.status_code == 409 and r.json()["detail"] == "Объединение нарушит семейное дерево: У гостя уже есть супруг(а)"
    db.expire_all()
    assert db.get(Guest, b["id"]) is not None
    c, d = _guest(manager_client, f"В{u}"), _guest(manager_client, f"Г{u}")
    link(c, kid, "parent")
    link(kid, d, "parent")                      # Г — внук В: объединение сделало бы В своим предком
    r = manager_client.post(MERGE, json={"keep_id": c["id"], "drop_id": d["id"]})
    assert r.status_code == 409 and r.json()["detail"] == \
        "Объединение нарушит семейное дерево: Нельзя стать своим предком: этот гость — потомок ребёнка"
    assert db.get(Guest, d["id"]) is not None
    assert manager_client.post(MERGE, json={"keep_id": a["id"], "drop_id": a["id"]}).status_code == 422


def test_merge_spouse_current_beats_former(manager_client, db):
    """У keep с W бывший брак, у дубля с W — действующий: остаётся действующий брак keep–W,
    связь дубля удаляется; если у keep уже есть другой действующий супруг — 409."""
    from app.modules.guests.application.catalog import Guest, GuestLink

    u = uniq()
    keep, drop, w = (_guest(manager_client, f"{n}{u}") for n in ("Оставить", "Дубль", "Жена"))

    def link(a, b, former):
        r = manager_client.post(f"{API}/guests/{a['id']}/links", json={"guest_id": b["id"], "kind": "spouse", "former": former})
        assert r.status_code == 200, r.text

    link(keep, w, True)
    link(w, drop, False)
    r = manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert r.status_code == 200, r.text
    assert [(x["guest_id"], x["result"]) for x in r.json()["moves"]["links"]] == [(w["id"], "current")]
    rows = db.scalars(select(GuestLink).where(GuestLink.kind == "spouse", (GuestLink.guest_a_id == w["id"])
                                              | (GuestLink.guest_b_id == w["id"]))).all()
    assert [(x.guest_a_id, x.guest_b_id, x.former) for x in rows] == [(keep["id"], w["id"], False)]

    k2, d2, w2, x2 = (_guest(manager_client, f"{n}2{u}") for n in ("Оставить", "Дубль", "Жена", "Другая"))
    link(k2, w2, True)
    link(k2, x2, False)
    link(d2, w2, False)
    r = manager_client.post(MERGE, json={"keep_id": k2["id"], "drop_id": d2["id"]})
    assert r.status_code == 409 and r.json()["detail"] == "Объединение нарушит семейное дерево: У гостя уже есть супруг(а)"
    db.expire_all()
    assert db.get(Guest, d2["id"]) is not None


def test_guests_filter_special_and_code(manager_role_client, manager_client):
    u = uniq()
    c1, c2 = make_code(manager_role_client), make_code(manager_role_client)
    a = _guest(manager_client, f"Особый{u}", special=True, vip_code_id=c1["id"])
    b = _guest(manager_client, f"Кодовый{u}", vip_code_id=c2["id"])
    c = _guest(manager_client, f"Обычный{u}")
    assert set(_ids(manager_client, q=u)) == {a["id"], b["id"], c["id"]}
    assert _ids(manager_client, q=u, special=True) == [a["id"]]
    assert _ids(manager_client, q=u, vip_code_id=c2["id"]) == [b["id"]]
    assert _ids(manager_client, q=u, special=True, vip_code_id=c2["id"]) == []
    row = next(x for x in _list(manager_client, q=u, vip_code_id=c2["id"])["rows"])
    assert (row["special"], row["vip_code"]) == (False, c2["code"])
    assert manager_client.get(LIST, params={"level": "vip"}).status_code == 200      # неизвестный параметр игнорируется
    assert set(_ids(manager_client, q=u, level="vip")) == {a["id"], b["id"], c["id"]}


def test_guests_sort_special(manager_role_client, manager_client):
    u = uniq()
    lo, hi = make_code(manager_role_client), make_code(manager_role_client)
    lo, hi = sorted((lo, hi), key=lambda x: x["code"])
    plain = _guest(manager_client, f"Аа{u}")
    s_hi = _guest(manager_client, f"Бб{u}", special=True, vip_code_id=hi["id"])
    s_lo = _guest(manager_client, f"Вв{u}", special=True, vip_code_id=lo["id"])
    s_none = _guest(manager_client, f"Гг{u}", special=True)
    coded = _guest(manager_client, f"Дд{u}", vip_code_id=lo["id"])
    # «Особые» первыми, внутри — по коду (без кода — после кодов), затем остальные так же
    assert _ids(manager_client, q=u, sort="special") == [s_lo["id"], s_hi["id"], s_none["id"], coded["id"], plain["id"]]
    assert _ids(manager_client, q=u, sort="special", dir="desc") == \
        [plain["id"], coded["id"], s_none["id"], s_hi["id"], s_lo["id"]]


def test_merge_special_and_code(manager_role_client, manager_client, db):
    c1, c2 = make_code(manager_role_client), make_code(manager_role_client)
    # у оставляемого нет ни ◆, ни кода — переходят от дубля
    keep, drop = _guest(manager_client, "СлитьА" + uniq()), _guest(manager_client, "СлитьБ" + uniq(),
                                                                  special=True, vip_code_id=c1["id"])
    r = manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert r.status_code == 200, r.text
    assert {"special", "vip_code_id"} <= set(r.json()["moves"]["profile"])
    card = manager_client.get(f"{API}/guests/{keep['id']}").json()
    assert (card["special"], card["vip_code_id"]) == (True, c1["id"])
    # свой код побеждает, ◆ — если он хотя бы у одного
    keep2 = _guest(manager_client, "СлитьВ" + uniq(), special=True, vip_code_id=c2["id"])
    drop2 = _guest(manager_client, "СлитьГ" + uniq(), vip_code_id=c1["id"])
    r = manager_client.post(MERGE, json={"keep_id": keep2["id"], "drop_id": drop2["id"]})
    assert r.status_code == 200, r.text
    assert "vip_code_id" not in r.json()["moves"]["profile"] and "special" not in r.json()["moves"]["profile"]
    card = manager_client.get(f"{API}/guests/{keep2['id']}").json()
    assert (card["special"], card["vip_code_id"]) == (True, c2["id"])
    # у оставляемого ◆ нет, у дубля есть, а коды разные — ◆ переходит, код остаётся
    keep3 = _guest(manager_client, "СлитьД" + uniq(), vip_code_id=c2["id"])
    drop3 = _guest(manager_client, "СлитьЕ" + uniq(), special=True, vip_code_id=c1["id"])
    assert manager_client.post(MERGE, json={"keep_id": keep3["id"], "drop_id": drop3["id"]}).status_code == 200
    card = manager_client.get(f"{API}/guests/{keep3['id']}").json()
    assert (card["special"], card["vip_code_id"]) == (True, c2["id"])


def test_merge_keeps_known_marriage_dates(manager_client):
    u = uniq()
    keep, drop, spouse = (_guest(manager_client, f"{n}{u}") for n in ("Оставить", "Дубль", "Супруг"))
    for guest, dates in [(keep, {"marriage_start": "2000-01-01"}),
                         (drop, {"marriage_start": "2001-01-01", "marriage_end": "2020-01-01"})]:
        response = manager_client.post(f"{API}/guests/{guest['id']}/links",
            json={"guest_id": spouse["id"], "kind": "spouse", "former": True, **dates})
        assert response.is_success, response.text
    result = manager_client.post(MERGE, json={"keep_id": keep["id"], "drop_id": drop["id"]})
    assert result.is_success, result.text
    links = manager_client.get(f"{API}/guests/{keep['id']}/card").json()["links"]
    marriage = next(link for link in links if link["kind"] == "spouse")
    assert (marriage["marriage_start"], marriage["marriage_end"]) == ("2000-01-01", "2020-01-01")
