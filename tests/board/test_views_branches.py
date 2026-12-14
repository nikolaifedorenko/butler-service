"""Ветви чтения видов «Шахматки» (board/application/views.py): инвертированный период,
пустой фонд в строках шахматки и в сводной загрузке, строка без ночей в фонде,
критерии выгрузки (флаги/сопровождение/особый гость/поиск), карточка несуществующей
брони, узлы «Загрузки» — ненайденный выбранный узел и период без объектов «без группы»."""
from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace

import pytest

from app.modules.board.application import views
from app.modules.board.application.views import BoardRow, ViewError
from app.modules.board.interface import readers
from app.modules.fund.application.catalog import UnitFlag
from app.modules.fund.application.fund_versions import CategoryInfo, UnitInfo
from app.modules.stays.application.view_filters import BoardFilters

DAY = dt.date(2029, 3, 10)
BAD_ID = 10**9 + 7


def test_check_window_rejects_inverted_period():
    with pytest.raises(ViewError, match="раньше начала"):
        views.check_window(DAY, DAY - dt.timedelta(days=2))


def test_board_rows_empty_fund():
    assert views._board_rows(SimpleNamespace(parts=[]), [DAY], BoardFilters()) == []


def test_load_zero_without_fund_nights():
    row = BoardRow(info=UnitInfo(1, "U1", 1, None, "", frozenset()),
                   category=CategoryInfo(1, "?", "", 0, 0.0, False, 0),
                   group_path=(), group="", labels=[], categories=[], in_fund=[])
    assert views._load(row, {}) == 0.0


def test_export_criteria_lists_all_filters(db):
    flag = UnitFlag(title="Тест" + uuid.uuid4().hex[:6])
    db.add(flag)
    db.commit()
    try:
        fund = SimpleNamespace(snapshots=lambda: [])
        f = BoardFilters(flag_ids=(flag.id,), escorted_only=True, special=True, q="  Иван  ")
        criteria = views._export_criteria(readers.views(db), fund, f, {})
        assert "Флаги:" in criteria and "Тест" in criteria
        assert "С сопровождением" in criteria
        assert "Особый гость" in criteria
        assert "Поиск: Иван" in criteria
        only_floor = views._export_criteria(readers.views(db), fund, BoardFilters(floor="2"), {})
        assert only_floor == "Этаж: 2"
    finally:
        db.delete(flag)
        db.commit()


def test_reservation_card_missing(db):
    with pytest.raises(LookupError, match="Бронь не найден"):
        views.reservation_card(readers.views(db), BAD_ID, "names")


def test_nodes_skips_unknown_group():
    fund = SimpleNamespace(snapshots=lambda: [])
    assert views._nodes(fund, BoardFilters(group_ids=(BAD_ID,))) == []


def test_nodes_without_ungrouped_units():
    snap = SimpleNamespace(groups={}, units={1: object()}, unit_path=lambda uid: (99,))
    fund = SimpleNamespace(snapshots=lambda: [snap])
    assert views._nodes(fund, BoardFilters()) == []


def test_occupancy_grid_empty_fund(db, monkeypatch):
    monkeypatch.setattr("app.modules.board.adapters.views.fund_for", lambda *a, **k: SimpleNamespace(parts=[]))
    out = views.occupancy_grid(readers.views(db), DAY, DAY + dt.timedelta(days=2), BoardFilters())
    assert out["nodes"] == []
    assert len(out["days"]) == 3
    assert out["total"]["path"] == [views.TOTAL]
    assert all(d["pct"] is None and d["total"] == 0 for d in out["total"]["days"])


def test_empty_reservation_move_matches_card_and_board(manager_role_client, manager_client):
    """У брони без состава после переезда совпадают назначения в карточке и на шахматке."""
    from tests.stays.helpers import API, create_res, make_category

    cat = make_category(manager_role_client, n_units=2)
    first, move, last = "2046-02-12", "2046-02-14", "2046-02-16"
    res = create_res(manager_client, cat, first, last, [], moves=[{"move_date": move, "category_id": cat["id"]}])
    card = manager_client.get(f"{API}/reservations/{res['id']}/card")
    assert card.status_code == 200, card.text
    assert card.json()["occupants"] == []
    board = manager_client.get(f"{API}/board/units", params={"first": first, "last": last, "category_ids": cat["id"]})
    assert board.status_code == 200, board.text
    bars = [bar for bar in board.json()["bars"] if bar["reservation_id"] == res["id"]]
    expected = [(first, cat["units"][0]["id"]), (move, cat["units"][1]["id"])]
    assert [(segment["start"], segment["unit_id"]) for segment in card.json()["segments"]] == expected
    assert sorted((bar["start"], bar["unit_id"]) for bar in bars) == expected
