"""Ветви покрытия батлерами: валидация области, ночи с выбранными гостями, снятие строк
при уходе гостей, кандидаты/«знает гостя», подмена и «добавить смену». Созданное через API
и ORM убирается за собой либо живёт в дальних датах демо-фона."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import delete, select, update

from app.modules.stays.adapters.orm import CoverageGuest, CoverageLine, Occupant, Reservation
from app.modules.stays.application import coverage as cov
from app.modules.stays.application import duty
from app.modules.stays.application.coverage import Scope
from app.modules.stays.application.reservations import ReservationInvalid
from app.modules.stays.interface._ops import coverage
from app.modules.timesheet.application import schedule_view
from app.modules.timesheet.application.catalog import ShiftType, TabelDay

from .helpers import API, create_res, make_category, make_guest


def _res(manager_role_client, manager_client, nights: int = 2, guests: int = 1,
         group_id: int | None = None, day: dt.date | None = None):
    from app.core.time import local_date
    d0 = day or (local_date() + dt.timedelta(days=30))
    cat = make_category(manager_role_client)
    gs = [make_guest(manager_client) for _ in range(guests)]
    body = [(g["id"], "main" if i == 0 else "guest", None, None) for i, g in enumerate(gs)]
    r = create_res(manager_client, cat, d0.isoformat(), (d0 + dt.timedelta(days=nights)).isoformat(),
                   body, group_id=group_id)
    return d0, gs, r


# ── валидация области ────────────────────────────────────────────────────────

def test_validate_scope_errors(db, manager_role_client, manager_client):
    with pytest.raises(ReservationInvalid, match="Укажите бронь или группу"):
        cov.validate_scope(coverage(db), Scope(None, None))
    with pytest.raises(ReservationInvalid, match="Бронь не найдена"):
        cov.validate_scope(coverage(db), Scope(10 ** 9, None))
    with pytest.raises(ReservationInvalid, match="Группа совместного проживания не найдена"):
        cov.validate_scope(coverage(db), Scope(None, 10 ** 9))
    _d0, gs, res = _res(manager_role_client, manager_client)
    with pytest.raises(ReservationInvalid, match="Гость не из этой брони"):
        cov.validate_scope(coverage(db), Scope(res["id"], None, frozenset({10 ** 9})))
    db.execute(update(Reservation).where(Reservation.id == res["id"]).values(status="cancelled"))
    db.commit()
    with pytest.raises(ReservationInvalid, match="назначать некого"):
        cov.validate_scope(coverage(db), Scope(res["id"], None))


def test_scope_nights_respects_guest_dates(db, manager_role_client, manager_client):
    from app.core.time import local_date
    d0 = local_date() + dt.timedelta(days=40)
    cat = make_category(manager_role_client)
    g1, g2 = make_guest(manager_client), make_guest(manager_client)
    res = create_res(manager_client, cat, d0.isoformat(), (d0 + dt.timedelta(days=3)).isoformat(),
                     [(g1["id"], "main", None, None),
                      (g2["id"], "guest", d0.isoformat(), (d0 + dt.timedelta(days=1)).isoformat())])
    members = cov.validate_scope(coverage(db), Scope(res["id"], None, frozenset({g2["id"]})))
    assert cov.scope_nights(coverage(db), Scope(res["id"], None, frozenset({g2["id"]})), members) == {d0}


# ── шаблон и правка по дням ──────────────────────────────────────────────────

def test_apply_template_validation(db):
    with pytest.raises(ReservationInvalid, match="два батлера"):
        cov.apply_template(coverage(db), Scope(1, None), "pair", [1], dt.date(2093, 1, 1), dt.date(2093, 1, 2),
                           False)
    with pytest.raises(ReservationInvalid, match="раньше начала"):
        cov.apply_template(coverage(db), Scope(1, None), "single", [1], dt.date(2093, 1, 2), dt.date(2093, 1, 1),
                           False)


def test_set_day_outside_nights(db, manager_role_client, manager_client):
    d0, _gs, res = _res(manager_role_client, manager_client)
    with pytest.raises(ReservationInvalid, match="гостей брони нет"):
        cov.set_day(coverage(db), Scope(res["id"], None), d0 + dt.timedelta(days=30), 1, False, "")


def test_delete_line_not_found(db):
    with pytest.raises(ReservationInvalid, match="Строка покрытия не найдена"):
        cov.delete_line(coverage(db), 10 ** 9)


# ── снятие строк, когда гостей уже нет ───────────────────────────────────────

def test_cleanup_unknown_reservation(db):
    assert cov.cleanup_lines(coverage(db), 10 ** 9) == []


def test_cleanup_trims_departed_guests(db, manager_role_client, manager_client, butlers):
    d0, gs, res = _res(manager_role_client, manager_client, guests=2)
    day = d0.isoformat()
    both = [g["id"] for g in gs]
    r = manager_client.put(f"{API}/coverage/day", json={"day": day, "reservation_id": res["id"],
                                                        "guest_ids": both, "employee_id": butlers["a"]})
    assert r.status_code == 200, r.text
    # повторная правка той же области: строка с выбранными гостями находится и заменяется
    r = manager_client.put(f"{API}/coverage/day", json={"day": day, "reservation_id": res["id"],
                                                        "guest_ids": both, "employee_id": butlers["b"]})
    assert r.status_code == 200, r.text
    db.execute(delete(Occupant).where(Occupant.reservation_id == res["id"],
                                      Occupant.guest_id == gs[1]["id"]))
    db.commit()
    assert cov.cleanup_lines(coverage(db), res["id"]) == []             # строка жива, уехавший гость снят
    db.commit()
    db.expire_all()
    line = db.scalar(select(CoverageLine).where(CoverageLine.reservation_id == res["id"]))
    kept = set(db.scalars(select(CoverageGuest.guest_id)
                          .where(CoverageGuest.coverage_id == line.id)))
    assert kept == {gs[0]["id"]}


def test_cleanup_group_trims_departed_guests(db, manager_role_client, manager_client, butlers):
    d0 = butlers["days"][6]
    cat = make_category(manager_role_client)
    gid = manager_client.post(f"{API}/groups", json={"title": "Г-ветки"}).json()["id"]
    g1, g2 = make_guest(manager_client), make_guest(manager_client)
    create_res(manager_client, cat, d0.isoformat(), (d0 + dt.timedelta(days=1)).isoformat(),
               [(g1["id"], "main", None, None)], group_id=gid)
    rb = create_res(manager_client, cat, d0.isoformat(), (d0 + dt.timedelta(days=1)).isoformat(),
                    [(g2["id"], "main", None, None)], group_id=gid)
    r = manager_client.put(f"{API}/coverage/day", json={"day": d0.isoformat(), "group_id": gid,
                                                        "guest_ids": [g1["id"], g2["id"]],
                                                        "employee_id": butlers["a"]})
    assert r.status_code == 200, r.text
    db.execute(delete(Occupant).where(Occupant.reservation_id == rb["id"]))
    db.commit()
    cov.cleanup_lines(coverage(db), rb["id"])
    db.commit()
    db.expire_all()
    line = db.scalar(select(CoverageLine).where(CoverageLine.group_id == gid))
    kept = set(db.scalars(select(CoverageGuest.guest_id)
                          .where(CoverageGuest.coverage_id == line.id)))
    assert kept == {g1["id"]}


# ── занятые дни и кандидаты ──────────────────────────────────────────────────

def test_covered_days_edges(db, manager_role_client, manager_client, butlers):
    assert cov._covered_days(coverage(db), [], Scope(1, None), []) == set()
    d0, gs, res = _res(manager_role_client, manager_client)
    member = db.get(Reservation, res["id"])
    far = d0 + dt.timedelta(days=30)
    assert cov._covered_days(coverage(db), [member], Scope(res["id"], None), [far]) == set()
    r = manager_client.put(f"{API}/coverage/day", json={"day": d0.isoformat(), "reservation_id": res["id"],
                                                        "guest_ids": [gs[0]["id"]],
                                                        "employee_id": butlers["a"]})
    assert r.status_code == 200, r.text
    scope = Scope(res["id"], None, frozenset({gs[0]["id"]}))
    assert cov._covered_days(coverage(db), [member], scope, [d0]) == {d0}   # гость уже ведётся явной строкой


def test_candidates_without_stays(db, manager_role_client, manager_client):
    d0, _gs, res = _res(manager_role_client, manager_client)
    with pytest.raises(ReservationInvalid, match="гостей брони нет"):
        cov.candidates(coverage(db), d0 + dt.timedelta(days=30), Scope(res["id"], None))


def test_known_guest_history(db, manager_role_client, manager_client, butlers):
    assert cov.known_guests(coverage(db), {10 ** 9}, dt.date(2093, 1, 1)) == {}
    from app.core.time import local_date
    past = local_date() - dt.timedelta(days=10)
    cat = make_category(manager_role_client)
    g = make_guest(manager_client)
    res = create_res(manager_client, cat, past.isoformat(), (past + dt.timedelta(days=2)).isoformat(),
                     [(g["id"], "main", None, None)])
    # прошлых строк покрытия ещё нет — история пуста
    assert cov.known_guests(coverage(db), {g["id"]}, past) == {}
    cov._add_line(coverage(db), Scope(res["id"], None, frozenset({g["id"]})), past + dt.timedelta(days=1),
                  butlers["a"], "manual")
    db.commit()
    known = cov.known_guests(coverage(db), {g["id"]}, local_date())
    assert known.get(butlers["a"]) == {g["id"]}


def test_replacement_list_deduplicates_group(db, manager_role_client, manager_client, butlers):
    """Батлер ведёт группу из двух броней и ушёл в отпуск: предупреждение по каждой броне,
    а запись «нужна подмена» — одна на группу."""
    d0 = butlers["days"][0]
    cat = make_category(manager_role_client)
    gid = manager_client.post(f"{API}/groups", json={"title": "Г-подмена"}).json()["id"]
    for _ in range(2):
        g = make_guest(manager_client)
        create_res(manager_client, cat, d0.isoformat(), (d0 + dt.timedelta(days=1)).isoformat(),
                   [(g["id"], "main", None, None)], group_id=gid)
    r = manager_client.put(f"{API}/coverage/day", json={"day": d0.isoformat(), "group_id": gid,
                                                        "employee_id": butlers["a"]})
    assert r.status_code == 200, r.text
    row = db.scalar(select(TabelDay).where(TabelDay.employee_id == butlers["a"],
                                           TabelDay.date == d0))
    old = row.code
    try:
        row.code = "ОТ"
        db.commit()
        out = cov.replacement_list(coverage(db), d0, d0)
        mine = [x for x in out if x["group_id"] == gid]
        assert len(mine) == 1 and mine[0]["employee_id"] == butlers["a"]
    finally:
        row.code = old
        db.commit()


# ── «добавить смену в График» ────────────────────────────────────────────────

def test_add_shift_guards(db, admin_client, butlers, monkeypatch):
    from app.core.auth import Principal
    from app.core.identity import User
    principal = Principal(db.scalar(select(User).where(User.username == "admin")), None)
    day = next(d for d in butlers["days"] if not butlers["on"](butlers["a"], d))
    with pytest.raises(ReservationInvalid, match="Смена словаря не найдена"):
        duty.add_shift(coverage(db).writer, {"schedule.edit"}, butlers["a"], day, 10 ** 9, principal)
    kind = db.scalar(select(ShiftType).where(ShiftType.kind == "work"))
    on = next(d for d in butlers["days"] if butlers["on"](butlers["a"], d))
    with pytest.raises(ReservationInvalid, match="уже есть смена"):
        duty.add_shift(coverage(db).writer, {"schedule.edit"}, butlers["a"], on, kind.id, principal)
    absence = db.scalars(select(ShiftType).where(ShiftType.kind == "absence")).first()
    with pytest.raises(ReservationInvalid, match="Смена словаря не найдена"):
        duty.add_shift(coverage(db).writer, {"schedule.edit"}, butlers["a"], day, absence.id, principal)
    monkeypatch.setattr(schedule_view, "add_preset_shift",
                        lambda *a, **k: (_ for _ in ()).throw(duty.ScheduleInputError("день не редактируем")))
    with pytest.raises(ReservationInvalid, match="день не редактируем"):
        duty.add_shift(coverage(db).writer, {"schedule.edit"}, butlers["a"], day, kind.id, principal)
