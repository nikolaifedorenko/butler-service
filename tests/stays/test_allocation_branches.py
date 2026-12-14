"""Ветви распределения (stays/application/allocation.py): отрезки объекта без фонда
(интервалы вне окна и разрыв между интервалами), OOO, закончившееся до сегодняшнего
утра — прошлое: активное распределение его пропускает."""
from __future__ import annotations

import datetime as dt

from app.modules.stays.application.allocation import absent_parts, run_allocation
from app.modules.stays.application.context import allocation_store
from app.modules.stays.domain.allocate import UnitSpan
from tests.stays.helpers import API, create_res, make_category, make_guest, units_of


def _span(unit_id: int, a: int, z: int) -> UnitSpan:
    return UnitSpan(unit_id, 1, 0, f"U{unit_id}", (), a, z)


def test_absent_parts_skips_spans_outside_window():
    """Интервалы объекта целиком до окна или после него пропускаются — без объекта весь диапазон."""
    spans = [_span(1, 10, 20), _span(1, 30, 40), _span(1, 100, 200)]
    assert absent_parts(spans, 1, 22, 28) == [(22, 28)]


def test_absent_parts_reports_gap_before_span():
    """Разрыв между интервалами объекта — отрезок (конец предыдущего, начало следующего)."""
    spans = [_span(1, 10, 20), _span(1, 26, 40)]
    assert absent_parts(spans, 1, 10, 40) == [(21, 25)]


def test_past_ooo_does_not_block_allocation(manager_role_client, manager_client, db):
    """OOO, закончившееся до сегодняшнего утра (AM), — прошлое: распределение его
    пропускает (только past_ooo), бронь после него получает объект. Прошлое OOO
    пишется напрямую в БД: API проверяет объект по фонду окна, а версия фонда
    тестовой категории начинается сегодня."""
    from app.core.time import local_date
    from app.modules.stays.adapters.orm import Ooo

    day = local_date()
    cat = make_category(manager_role_client, n_units=1)
    unit = cat["units"][0]["id"]
    db.add(Ooo(unit_id=unit, start=day - dt.timedelta(days=4), start_half="PM",
               end=day - dt.timedelta(days=1), end_half="AM", reason="Прошлый ремонт", version=1))
    db.commit()
    guest = make_guest(manager_client, "РаспредПрошлое")
    res = create_res(manager_client, cat, (day + dt.timedelta(days=10)).isoformat(),
                     (day + dt.timedelta(days=12)).isoformat(), [(guest["id"], "main", None, None)])
    run_allocation(allocation_store(db))
    fresh = manager_client.get(f"{API}/reservations/{res['id']}").json()
    assert units_of(fresh) == [unit]
