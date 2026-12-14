"""Устаревшая версия записи фонда проверяется после ожидания замка шахматки."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import pytest
from sqlalchemy import select, text

from app.core.audit import AuditLog
from app.core.auth import Principal
from app.core.db import transaction
from app.core.identity import User
from app.modules.stays.adapters.orm import Block, Ooo
from app.modules.stays.application import block_edit, ooo_edit
from app.modules.stays.interface._ops import availability

from .helpers import API, make_category


@pytest.mark.parametrize("entry", ["ooo", "blocks"])
@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_stale_update_or_delete_after_waiting_for_fund_lock(
        app_stack, db, manager_role_client, manager_client, entry, method):
    if entry == "ooo":
        category = make_category(manager_role_client, n_units=1)
        body = {"unit_id": category["units"][0]["id"], "reason": "До правки"}
        service, payload, model, field, target = ooo_edit, ooo_edit.OooPut, Ooo, "reason", "ooo"
    else:
        body = {"title": "До правки"}
        service, payload, model, field, target = block_edit, block_edit.BlockPut, Block, "title", "block"
    body.update(start="2048-12-10", end="2048-12-13")
    created = manager_client.post(f"{API}/{entry}", json=body)
    assert created.status_code == 200, created.text
    row_id = created.json()["result"]["id"]
    path = f"{API}/{entry}/{row_id}"
    session = app_stack["SessionLocal"]

    with ThreadPoolExecutor(max_workers=1) as pool, session() as first, session() as observer:
        with transaction(first):
            actor = first.scalar(select(User).where(User.username == "admin"))
            principal = Principal(actor, None, gate_permissions={"stays.overbook"})
            saved = service.save(availability(first), principal, payload.model_validate({
                **body, "version": 1, field: "Первая правка",
            }), row_id, preview_only=False)
            assert saved["result"]["version"] == 2
            owner = first.scalar(text("SELECT pg_backend_pid()"))
            args = {"json": {**body, "version": 1, field: "Устаревшая правка"}} if method == "PUT" else {
                "params": {"version": 1},
            }
            pending = pool.submit(manager_client.request, method, path, **args)
            deadline = monotonic() + 10
            wait = text("""SELECT EXISTS (
                SELECT 1 FROM pg_locks
                WHERE locktype = 'advisory' AND NOT granted
                  AND :owner = ANY(pg_blocking_pids(pid))
            )""")
            while not observer.scalar(wait, {"owner": owner}):
                assert not pending.done() and monotonic() < deadline, "Запрос не дождался замка шахматки"
                sleep(0.01)
        result = pending.result(timeout=15)

    assert result.status_code == 409, result.text
    stored = db.get(model, row_id)
    assert stored is not None and stored.version == 2
    assert getattr(stored, field) == "Первая правка"
    history = db.scalars(select(AuditLog).where(
        AuditLog.action == f"stays_{target}", AuditLog.target == f"{target}:{row_id}",
    ).order_by(AuditLog.id)).all()
    assert len(history) == 2
    assert history[-1].payload["diff"][field] == ["До правки", "Первая правка"]
