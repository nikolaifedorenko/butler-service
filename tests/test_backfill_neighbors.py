from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Barrier

import pytest
from sqlalchemy import delete, select

from app.core.audit import AuditLog
from app.core.time import from_local, local_date, now
from app.modules.people.models import Employee
from app.modules.timesheet.adapters.orm import PeriodClosing, Punch
from app.modules.timesheet.adapters.sql_batch_transaction import SqlBatchTransaction
from app.modules.timesheet.adapters.sql_punch import SqlPunchAdapter
from app.modules.timesheet.application import punches

from .conftest import isolated_employee


@pytest.fixture
def history(db):
    day = local_date() - dt.timedelta(days=2)
    with isolated_employee("Сотрудник для проверки истории отметок") as employee_id:
        db.get(Employee, employee_id).hired_at = day - dt.timedelta(days=10)
        db.commit()
        try:
            yield employee_id, day
        finally:
            db.rollback()
            db.execute(delete(AuditLog).where(AuditLog.target == f"employee:{employee_id}"))
            db.commit()


def _at(history, hour, minute=0):
    return dt.datetime.combine(history[1], dt.time(hour, minute))


def _seed(db, history, marks):
    db.add_all(Punch(employee_id=history[0], ts=from_local(_at(history, hour)), kind=kind, source="web")
               for hour, kind in marks)
    db.commit()


def _submit(client, history, kind, hour, minute=0):
    return client.post("/api/punches", json={
        "employee_id": history[0], "kind": kind, "ts": _at(history, hour, minute).isoformat(),
    })


def _audit(db, history):
    return list(db.scalars(select(AuditLog.action).where(AuditLog.target == f"employee:{history[0]}")
                           .order_by(AuditLog.id)))


def _journal(db, history):
    return [(p.kind, p.ts) for p in db.scalars(select(Punch).where(Punch.employee_id == history[0])
                                             .order_by(Punch.ts, Punch.id))]


@pytest.mark.parametrize("kind", ["in", "auto"])
def test_repeated_backfill_keeps_one_mark_and_one_audit(manager_client, history, db, kind):
    assert _submit(manager_client, history, kind, 0, 30).status_code == 200
    repeat = _submit(manager_client, history, kind, 0, 30)
    assert repeat.status_code == 409, repeat.text
    assert "00:30" in repeat.json()["detail"]
    assert _journal(db, history) == [("IN", from_local(_at(history, 0, 30)))]
    assert _audit(db, history) == ["punch_in_backfill"]


def test_parallel_backfill_is_serialized_in_postgresql(manager_client, admin_client, history, monkeypatch, db):
    started = Barrier(2)

    def bypass_process_lock(employee_id):
        assert employee_id == history[0]
        started.wait(timeout=10)
        return nullcontext()

    monkeypatch.setattr(punches, "_lock_for", bypass_process_lock)
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(_submit, client, history, "in", 11) for client in (manager_client, admin_client)]
        assert sorted(request.result(timeout=15).status_code for request in requests) == [200, 409]
    assert len(_journal(db, history)) == 1
    assert _audit(db, history) == ["punch_in_backfill"]


@pytest.mark.parametrize(("kind", "hour"), [("in", 14), ("out", 14), ("out", 9)])
def test_backfill_cannot_move_a_recorded_shift_boundary(manager_client, history, db, kind, hour):
    _seed(db, history, [(8, "IN"), (12, "OUT"), (16, "IN"), (20, "OUT")])
    lo = from_local(_at(history, 0))
    hi = lo + dt.timedelta(days=1)
    adapter = SqlPunchAdapter(db, now())
    before = adapter.marks_between(str(history[0]), lo, hi)

    response = _submit(manager_client, history, kind, hour)
    assert response.status_code == 409, response.text
    assert len(_journal(db, history)) == 4
    assert adapter.marks_between(str(history[0]), lo, hi) == before
    assert _audit(db, history) == []


def test_missing_departure_can_be_inserted_before_next_arrival(manager_client, history, db):
    _seed(db, history, [(8, "IN"), (16, "IN"), (20, "OUT")])
    response = _submit(manager_client, history, "auto", 12)
    assert response.status_code == 200, response.text
    assert response.json()["punch"]["kind"] == "OUT"
    assert _journal(db, history) == [
        (kind, from_local(_at(history, hour))) for hour, kind in [(8, "IN"), (12, "OUT"), (16, "IN"), (20, "OUT")]
    ]


def _submit_session(client, history, start, end):
    return client.post("/api/punches/backfill-session", json={
        "employee_id": history[0], "ts": start.isoformat(), "end_ts": end.isoformat(),
    })


def test_whole_missed_shift_is_added_without_moving_existing_shifts(manager_client, history, db):
    _seed(db, history, [(8, "IN"), (12, "OUT"), (16, "IN"), (20, "OUT")])
    result = _submit_session(manager_client, history, _at(history, 13), _at(history, 15))
    assert result.status_code == 200, result.text
    assert result.json()["punch"]["kind"] == "IN"
    assert result.json()["end_punch"]["kind"] == "OUT"
    repeated = _submit_session(manager_client, history, _at(history, 13), _at(history, 15))
    assert repeated.status_code == 409, repeated.text
    assert _journal(db, history) == [(kind, from_local(_at(history, hour))) for hour, kind in
                                     [(8, "IN"), (12, "OUT"), (13, "IN"), (15, "OUT"), (16, "IN"), (20, "OUT")]]
    assert _audit(db, history) == ["punch_in_backfill", "punch_out_backfill"]


def test_missed_shift_can_cross_local_midnight(manager_client, history, db):
    start = _at(history, 20)
    end = _at(history, 4) + dt.timedelta(days=1)
    result = _submit_session(manager_client, history, start, end)
    assert result.status_code == 200, result.text
    assert _journal(db, history) == [("IN", from_local(start)), ("OUT", from_local(end))]


def test_overlapping_missed_shift_is_rejected_without_creating_either_punch(manager_client, history, db):
    _seed(db, history, [(14, "IN"), (16, "OUT")])
    response = _submit_session(manager_client, history, _at(history, 13), _at(history, 15))
    assert response.status_code == 409, response.text
    assert _journal(db, history) == [("IN", from_local(_at(history, 14))), ("OUT", from_local(_at(history, 16)))]
    assert _audit(db, history) == []


def test_missed_shift_needs_backfill_permissions(employee_client, history, db):
    response = _submit_session(employee_client, history, _at(history, 13), _at(history, 15))
    assert response.status_code == 403, response.text
    assert _journal(db, history) == []
    assert _audit(db, history) == []


def test_missed_shift_rolls_back_both_marks_when_second_audit_fails(manager_client, history, db, monkeypatch):
    original_audit = SqlBatchTransaction.audit

    def reject_departure(db, principal, action, *args):
        if action == "punch_out_backfill":
            raise RuntimeError("Журнал аудита недоступен")
        original_audit(db, principal, action, *args)

    monkeypatch.setattr(SqlBatchTransaction, "audit", reject_departure)
    with pytest.raises(RuntimeError, match="Журнал аудита недоступен"):
        _submit_session(manager_client, history, _at(history, 13), _at(history, 15))
    assert _journal(db, history) == []
    assert _audit(db, history) == []


def test_missed_shift_respects_frozen_period(manager_client, history, db):
    employee_id, day = history
    this_month = day.replace(day=1)
    following_month = (this_month + dt.timedelta(days=32)).replace(day=1)
    rows = [PeriodClosing(employee_id=employee_id, period_start=start,
                          period_end=(start + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1))
            for start in (this_month, following_month)]
    db.add_all(rows)
    db.commit()
    try:
        response = _submit_session(manager_client, history, _at(history, 13), _at(history, 15))
        assert response.status_code == 409, response.text
        assert "следующий уже закрыт" in response.json()["detail"]
        assert _journal(db, history) == []
        assert _audit(db, history) == []
    finally:
        for row in rows:
            db.delete(row)
        db.commit()
