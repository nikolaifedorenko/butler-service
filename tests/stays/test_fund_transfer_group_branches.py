"""Ветви перевода броней (stays/application/fund_publish.py): перевод члена группы —
аудит и всем членам, цикл продолжается."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from sqlalchemy import select

from app.core.auth import Principal
from app.core.identity import User
from app.modules.stays.adapters.orm import Reservation, StayGroup
from app.modules.stays.application import allocation, fund_publish
from app.modules.stays.application.context import allocation_store


def test_transfer_covers_group_members(db):
    from app.modules.fund.application.catalog import CategoryState

    category_id = db.scalar(select(CategoryState.category_id).limit(1))
    group = StayGroup(title="Группа перевода")
    db.add(group)
    db.flush()
    day = dt.date(2029, 4, 10)
    members = [Reservation(number=f"TR-G{i}", check_in=day, check_out=day + dt.timedelta(days=2),
                           category_id=category_id, search_text=f"trg{i}", status="confirmed",
                           group_id=group.id)
               for i in range(3)]
    db.add_all(members)
    db.flush()
    # Стабилизируем юниты по всему окну, чтобы снимки членов группы совпадали
    # и ложная ветка срабатывала не на последней итерации.
    allocation.run_allocation(allocation_store(db))
    user = db.scalar(select(User).where(User.username == "admin"))
    version = SimpleNamespace(valid_from=day, id=1)
    try:
        out = fund_publish._transfer(db, Principal(user, None), version,
                                     fund_publish.Transfer(members[0].id, category_id), {category_id})
        assert out["reservation_id"] == members[0].id   # остальные два — без изменений, дуга отказа
    finally:
        db.rollback()
