"""Ветви словаря «Смены и отсутствия» (timesheet/application/shift_dictionary.py):
окна без несущих часы кода пропускаются, конфликт кода при переименовании смены,
нельзя снять «выходной по умолчанию» без другого носителя, сохранение без
изменений, архивация смены «выходной по умолчанию» запрещена."""
from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict
from app.core.identity import User
from app.modules.people.application import Employee
from app.modules.timesheet.adapters.sql_settings import SqlSettingsAdapter
from app.modules.timesheet.adapters.sql_shift_dictionary import SqlShiftDictionary
from app.modules.timesheet.application import shift_dictionary as sd
from app.modules.timesheet.application.catalog import ShiftRevision, ShiftType
from app.modules.timesheet.domain.settings.defaults import default_settings
from app.modules.timesheet.domain.settings.types import Window


def _principal(db, username: str = "admin") -> Principal:
    user = db.scalar(select(User).where(User.username == username))
    assert user is not None, username
    return Principal(user, db.get(Employee, user.employee_id) if user.employee_id else None)


def _payload(st: ShiftType, **kw) -> sd.ShiftTypeIn:
    base: dict[str, Any] = dict(code=st.code, name=st.name, kind=st.kind, start_time=st.start_time,
                end_time=st.end_time, overnight=st.overnight, color=st.color,
                sort_order=st.sort_order, is_working=st.is_working,
                counts_as_worked=st.counts_as_worked, is_default_off=st.is_default_off,
                doc_type=st.doc_type or "", punch_in_allowed=st.punch_in_allowed,
                punch_out_allowed=st.punch_out_allowed)
    base.update(kw)
    return sd.ShiftTypeIn(**base)


def test_tabel_values_skips_window_without_hours_code(db, monkeypatch):
    """Окно вида, чей код не несёт часы (например служебный), в выборке не появляется."""
    st = dataclasses.replace(default_settings(), windows={
        "ZZZ 8": Window(8 * 60, 20 * 60), "Я 12": Window(8 * 60, 20 * 60)})
    monkeypatch.setattr(SqlSettingsAdapter, "load", lambda self, period: st)
    values = sd.tabel_values(SqlShiftDictionary(db))
    assert [v["value"] for v in values] == ["Я 12"]


def test_update_shift_type_code_conflict(db):
    a = ShiftType(code="U" + uuid.uuid4().hex[:8], name="А", kind="work")
    b = ShiftType(code="U" + uuid.uuid4().hex[:8], name="Б", kind="work")
    db.add_all([a, b])
    db.flush()
    try:
        with pytest.raises(Conflict, match="уже существует"):
            sd.update_shift_type(SqlShiftDictionary(db), _principal(db), a.id, _payload(a, code=b.code))
    finally:
        db.rollback()
        db.execute(delete(ShiftRevision).where(ShiftRevision.shift_type_id.in_([a.id, b.id])))
        db.execute(delete(ShiftType).where(ShiftType.id.in_([a.id, b.id])))
        db.commit()


def test_default_off_is_protected(db):
    """«Выходной по умолчанию»: признак нельзя снять, пока не отмечена другая смена,
    и саму смену нельзя архивировать."""
    st = ShiftType(code="U" + uuid.uuid4().hex[:8], name="Выходной тест", kind="absence",
                   is_default_off=True)
    db.add(st)
    db.commit()
    try:
        with pytest.raises(Conflict, match="единственная"):
            sd.update_shift_type(SqlShiftDictionary(db), _principal(db), st.id, _payload(st, is_default_off=False))
        with pytest.raises(Conflict, match="Нельзя архивировать"):
            sd.archive_shift_type(SqlShiftDictionary(db), _principal(db), st.id)
    finally:
        db.rollback()
        db.execute(delete(ShiftType).where(ShiftType.id == st.id))
        db.commit()


def test_default_off_can_move_to_another(db):
    """При второй смене с признаком «выходной по умолчанию» снять его у первой можно."""
    st = ShiftType(code="U" + uuid.uuid4().hex[:8], name="Выходной тест", kind="absence",
                   is_default_off=True)
    other = ShiftType(code="U" + uuid.uuid4().hex[:8], name="Выходной запасной", kind="absence",
                      is_default_off=True)
    db.add_all([st, other])
    db.commit()
    try:
        out = sd.update_shift_type(SqlShiftDictionary(db), _principal(db), st.id, _payload(st, is_default_off=False))
        assert out["is_default_off"] is False
    finally:
        db.rollback()
        db.execute(delete(ShiftRevision).where(ShiftRevision.shift_type_id.in_([st.id, other.id])))
        db.execute(delete(ShiftType).where(ShiftType.id.in_([st.id, other.id])))
        db.commit()


def test_update_shift_type_without_changes(db):
    st = db.scalar(select(ShiftType).where(ShiftType.is_default_off.is_(False)).limit(1))
    assert st is not None
    out = sd.update_shift_type(SqlShiftDictionary(db), _principal(db), st.id, _payload(st))
    assert out["id"] == st.id
