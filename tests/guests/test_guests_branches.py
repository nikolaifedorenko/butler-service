"""Ветви прикладного слоя гостей: настраиваемые поля, сохранение профиля, подписи связей,
публичная обёртка add_link, гарды add_links/update_link/delete_link, пожелания."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete

from app.modules.fund.application.fund import FundConflict
from app.modules.guests.adapters.orm import CustomField, Guest, GuestLink
from app.modules.guests.application import guests
from app.modules.guests.application.guests import GuestError


def _guest(db, **kw) -> Guest:
    g = Guest(last_name="Ветки" + uuid.uuid4().hex[:6], **kw)
    db.add(g)
    db.commit()
    return g


def _field(db, code: str, kind: str, choices: list | None = None) -> CustomField:
    f = CustomField(target="guest", code=code + uuid.uuid4().hex[:4], title=f"Поле {code}",
                    kind=kind, choices=choices or [])
    db.add(f)
    db.commit()
    return f


def _drop(db, *rows) -> None:
    db.rollback()
    guest_ids = [r.id for r in rows if isinstance(r, Guest)]
    if guest_ids:
        db.execute(delete(GuestLink).where(GuestLink.guest_a_id.in_(guest_ids)
                                           | GuestLink.guest_b_id.in_(guest_ids)))
    for row in rows:
        db.execute(delete(type(row)).where(type(row).id == row.id))
    db.commit()


# ── настраиваемые поля ───────────────────────────────────────────────────────

def test_validate_fields_branches(db):
    flag = _field(db, "vip", "bool")
    day = _field(db, "since", "date")
    club = _field(db, "club", "choice", ["золото", "платина"])
    note = _field(db, "note", "text")
    try:
        out = guests.validate_fields(db, "guest", {
            flag.code: True, day.code: "2026-12-06", club.code: "золото",
            note.code: "x" * 600})
        assert out[flag.code] is True and out[day.code] == "2026-12-06"
        assert out[club.code] == "золото" and len(out[note.code]) == 500
        assert guests.validate_fields(db, "guest", {note.code: "", club.code: None}) == {}
        with pytest.raises(GuestError, match="нужно да или нет"):
            guests.validate_fields(db, "guest", {flag.code: "да"})
        with pytest.raises(GuestError, match="нужна дата"):
            guests.validate_fields(db, "guest", {day.code: "6 декабря"})
        with pytest.raises(GuestError, match="значения нет в списке"):
            guests.validate_fields(db, "guest", {club.code: "бронза"})
    finally:
        _drop(db, flag, day, club, note)


# ── сохранение профиля ───────────────────────────────────────────────────────

def test_save_guest_validation(db):
    with pytest.raises(GuestError, match="«Особый гость» — да или нет"):
        guests.save_guest(db, {"last_name": "Х", "special": "да"}, None)
    with pytest.raises(GuestError, match="Пол гостя"):
        guests.save_guest(db, {"last_name": "Х", "gender": "x"}, None)
    with pytest.raises(GuestError, match="Гость не найден"):
        guests.save_guest(db, {"last_name": "Х"}, 10 ** 9)


# ── связи ────────────────────────────────────────────────────────────────────

def test_link_label_fallback(db):
    a, b = _guest(db), _guest(db, gender="f")
    try:
        spouse = GuestLink(guest_a_id=a.id, guest_b_id=b.id, kind="spouse", former=True)
        assert guests._link_label(spouse, True, "f") == "бывшая жена"
        partner = GuestLink(guest_a_id=a.id, guest_b_id=b.id, kind="partner")
        assert guests._link_label(partner, True, "f") == "партнёр"
        parent = GuestLink(guest_a_id=a.id, guest_b_id=b.id, kind="parent")
        assert guests._link_label(parent, True, "f") == "дочь"
        colleague = GuestLink(guest_a_id=a.id, guest_b_id=b.id, kind="colleague")
        assert guests._link_label(colleague, True, "f") == "коллега"
        mystery = GuestLink(guest_a_id=a.id, guest_b_id=b.id, kind="неизвестный")
        assert guests._link_label(mystery, True, "f") == "связь"
    finally:
        _drop(db, a, b)


def test_add_link_public_wrapper(db):
    a, b = _guest(db), _guest(db)
    try:
        row = guests.add_link(db, a.id, b.id, "colleague")
        assert (row.guest_a_id, row.guest_b_id, row.kind) == (a.id, b.id, "colleague")
        db.execute(delete(GuestLink).where(GuestLink.id == row.id))
        db.commit()
    finally:
        _drop(db, a, b)


def test_add_links_guards(db):
    a, b, parent2 = _guest(db), _guest(db), _guest(db)
    try:
        with pytest.raises(GuestError, match="только для связи родитель"):
            guests.add_links(db, a.id, "colleague", other_id=b.id, other_is_parent=True)
        with pytest.raises(GuestError, match="Второй родитель совпадает с первым"):
            guests.add_links(db, a.id, "parent", other_id=b.id, also_parent_id=a.id)
        with pytest.raises(GuestError, match="только у нового супруга"):
            guests.add_links(db, a.id, "colleague", other_id=b.id, also_former_id=1)
        with pytest.raises(GuestError, match="Гость не найден"):
            guests.add_links(db, 10 ** 9, "colleague", other_id=b.id)
        with pytest.raises(FundConflict, match="Родительские связи изменились"):
            guests.add_links(db, a.id, "parent", other_id=b.id, expected_parent_ids=[parent2.id])
        with pytest.raises(GuestError, match="только для существующего ребёнка"):
            guests.add_links(db, a.id, "colleague", other_id=b.id, expected_parent_ids=[])
        # совпадающий список родителей проходит сверку — связь создаётся
        rows, other = guests.add_links(db, a.id, "parent", other_id=b.id, expected_parent_ids=[])
        assert other == b.id and rows[0].kind == "parent"
        db.execute(delete(GuestLink).where(GuestLink.id.in_([r.id for r in rows])))
        db.commit()
    finally:
        _drop(db, a, b, parent2)


def test_update_link_requires_patch(db):
    a, b = _guest(db), _guest(db)
    row = GuestLink(guest_a_id=a.id, guest_b_id=b.id, kind="spouse")
    db.add(row)
    db.commit()
    try:
        with pytest.raises(GuestError, match="Укажите статус или даты брака"):
            guests.update_link(db, row.id, {})
    finally:
        _drop(db, a, b)


def test_delete_link_not_found(db):
    with pytest.raises(GuestError, match="Связь не найдена"):
        guests.delete_link(db, 10 ** 9)


def test_apply_links_skips_inverted_marriage_range(db):
    """Даты брака дубля не образуют корректный диапазон с датами keep — прежние не трогаем."""
    import datetime as dt

    keep, drop, wife = _guest(db), _guest(db), _guest(db)
    mine = GuestLink(guest_a_id=keep.id, guest_b_id=wife.id, kind="spouse", former=True,
                     marriage_start=dt.date(2020, 1, 1))
    theirs = GuestLink(guest_a_id=drop.id, guest_b_id=wife.id, kind="spouse", former=True,
                       marriage_end=dt.date(2010, 1, 1))
    db.add_all([mine, theirs])
    db.commit()
    try:
        plan = guests.plan_links(db, keep.id, drop.id)
        guests.apply_links(db, plan, keep.id)
        db.expire_all()
        stored = db.get(GuestLink, mine.id)
        assert stored.marriage_start == dt.date(2020, 1, 1) and stored.marriage_end is None
    finally:
        _drop(db, keep, drop, wife)


# ── пожелания ────────────────────────────────────────────────────────────────

def test_save_prefs_validation(db):
    g = _guest(db)
    try:
        with pytest.raises(GuestError, match="не больше"):
            guests.save_prefs(db, g.id, [{"kind": "flag", "ref_id": i, "priority": 1}
                                          for i in range(1, guests.MAX_PREFS + 2)])
        with pytest.raises(GuestError, match="Вид пожелания"):
            guests.save_prefs(db, g.id, [{"kind": "планета", "ref_id": 1, "priority": 1}])
        with pytest.raises(GuestError, match="Приоритет — от 1"):
            guests.save_prefs(db, g.id, [{"kind": "flag", "ref_id": 1, "priority": 0}])
        with pytest.raises(GuestError, match="указано дважды"):
            guests.save_prefs(db, g.id, [{"kind": "flag", "ref_id": 1, "priority": 1},
                                          {"kind": "flag", "ref_id": 1, "priority": 2}])
    finally:
        _drop(db, g)


def test_save_prefs_unknown_guest(db):
    with pytest.raises(GuestError, match="Гость не найден"):
        guests.save_prefs(db, 10 ** 9, [])
