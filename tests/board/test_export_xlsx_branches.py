"""Ветви выгрузки шахматки в Excel (board/application/export.py): полоса без объекта
(овербукинг) в индекс занятости не входит, батлеры покрытия попадают в колонку
«Батлеры», no-show брони считаются в строке «Не заехали» сводки."""
from __future__ import annotations

import datetime as dt
import io
from types import SimpleNamespace

from openpyxl import load_workbook
from sqlalchemy import update

from app.modules.board.application import export as be
from app.modules.stays.application.catalog import Reservation
from tests.stays.helpers import API, create_res, make_category, make_guest

Q = {"first": "2037-02-01", "last": "2037-02-07"}


def test_export_skips_unassigned_bar_in_occupancy_index(manager_role_client, manager_client, occupancy_client):
    """Овербукинг: вторая бронь без объекта — в листе «Брони» объект «без объекта»,
    а в индекс занятости (и в клетки «Шахматки») её полоса не входит."""
    cat = make_category(manager_role_client, n_units=1)
    first_guest, second_guest = make_guest(manager_client), make_guest(manager_client)
    create_res(manager_client, cat, "2037-02-02", "2037-02-05", [(first_guest["id"], "main", None, None)])
    create_res(manager_client, cat, "2037-02-03", "2037-02-04", [(second_guest["id"], "main", None, None)])
    r = occupancy_client.get(f"{API}/export", params={**Q, "kind": "anon"})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    assert any(row[0] == "без объекта" for row in wb["Брони"].values)
    unit_row = next(row for row in wb["Шахматка"].values if row[0] == cat["units"][0]["label"])
    assert unit_row[3] == "занято" and unit_row[4] == "занято" and unit_row[5] == "занято"


def test_full_export_lists_cover_butlers(manager_role_client, manager_client, monkeypatch):
    """Колонка «Батлеры» строится из покрытия дня: оба батлеры гостя — с датой ночи."""
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client)
    res = create_res(manager_client, cat, "2037-02-02", "2037-02-05", [(guest["id"], "main", None, None)])
    day = dt.date(2037, 2, 2)

    def fake_context(db, first, last, who, **kw):
        return SimpleNamespace(
            days=lambda: [day],
            cover=lambda d: SimpleNamespace(by_guest={(res["id"], 1): (55, 56)}),
            name=lambda e: f"Имя{e}",
            guest_name=lambda gid: "Гость",
            occ={},
        )

    monkeypatch.setattr(be, "load_context", fake_context)
    r = manager_role_client.get(f"{API}/export", params={**Q, "kind": "full"})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    row = next(row for row in wb["Брони"].values if row[6] == res["number"])
    assert row[14] == "Имя55: 02.02; Имя56: 02.02"


def test_export_counts_no_show_in_summary(manager_role_client, manager_client, occupancy_client, db):
    """No-show с заездом в окне — строка «Не заехали» сводки: 1 в колонке дня заезда."""
    cat = make_category(manager_role_client, n_units=1)
    res = create_res(manager_client, cat, "2037-02-03", "2037-02-05")
    db.execute(update(Reservation).where(Reservation.id == res["id"]).values(status="no_show"))
    db.commit()
    r = occupancy_client.get(f"{API}/export", params={**Q, "kind": "anon"})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    row = next(row for row in wb["Сводка"].values if row[0] == "Не заехали")
    assert row[4] == 1 and row[3] == 0     # 03.02 — день заезда, 02.02 — пусто
