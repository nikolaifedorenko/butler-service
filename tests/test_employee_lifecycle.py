"""Ветви жизненного цикла сотрудника: история должностей и блоков, шаблоны, увольнение,
повторный приём. Синтетические сотрудники удаляются за собой."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict, NotFound, Validation
from app.core.identity import User
from app.core.sessions import find_session, open_session, revoke_user_sessions
from app.core.time import now as factor_now
from app.modules.cars.adapters.orm import Car, CarHistory
from app.modules.employees.adapters.store import SqlEmployeeStore
from app.modules.employees.application import lifecycle as lc
from app.modules.employees.interface.employees import employee_store
from app.modules.people.models import Employee, EmploymentPeriod, PositionHistory
from app.modules.timesheet.models import BlockAssignment

D1, D2, D3 = dt.date(2093, 1, 1), dt.date(2093, 2, 1), dt.date(2093, 3, 1)


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _emp(db, **kw) -> Employee:
    emp = Employee(full_name="Жц Тестов " + uuid.uuid4().hex[:6], **kw)
    db.add(emp)
    db.commit()
    return emp


def _block(db, emp, group: str, start: dt.date, end: dt.date | None, pattern: dict | None = None):
    rec = BlockAssignment(employee_id=emp.id, group=group, start_date=start, end_date=end,
                          pattern=pattern or {})
    db.add(rec)
    db.commit()
    return rec


def _blocks(db, emp) -> list[BlockAssignment]:
    db.expire_all()
    return list(db.scalars(select(BlockAssignment).where(BlockAssignment.employee_id == emp.id)
                           .order_by(BlockAssignment.start_date)))


def _drop(db, emp, *extra) -> None:
    db.rollback()
    db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
    db.execute(delete(PositionHistory).where(PositionHistory.employee_id == emp.id))
    db.execute(delete(EmploymentPeriod).where(EmploymentPeriod.employee_id == emp.id))
    for row in extra:
        db.execute(delete(type(row)).where(type(row).id == row.id))
    db.execute(delete(Employee).where(Employee.id == emp.id))
    db.commit()


# ── помощники ────────────────────────────────────────────────────────────────

def test_parse_date_invalid():
    with pytest.raises(Validation, match="ГГГГ-ММ-ДД"):
        lc.parse_date("06.12.2026")


def test_touch_position_closes_previous(db):
    emp = _emp(db)
    try:
        lc.touch_position(employee_store(db), emp, "Официант", D1)
        db.commit()
        lc.touch_position(employee_store(db), emp, "Старший официант", D2)
        db.commit()
        rows = list(db.scalars(select(PositionHistory)
                               .where(PositionHistory.employee_id == emp.id)
                               .order_by(PositionHistory.start_date)))
        assert [(r.position, r.start_date, r.end_date) for r in rows] == [
            ("Официант", D1, D2 - dt.timedelta(days=1)), ("Старший официант", D2, None)]
    finally:
        _drop(db, emp)


def test_normalize_block_history_edges(db):
    emp = _emp(db)
    try:
        lc.normalize_block_history(employee_store(db), emp)                       # без записей — ничего
        # полное поглощение: период с той же датой начала исчезает
        _block(db, emp, "Смена 1", D1, D1 + dt.timedelta(days=1))
        _block(db, emp, "Смена 2", D1, None)
        lc.normalize_block_history(employee_store(db), emp)
        db.commit()
        assert [(r.group, r.start_date, r.end_date) for r in _blocks(db, emp)] == [("Смена 2", D1, None)]
        # склейка соседних периодов одной группы
        db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
        db.commit()
        _block(db, emp, "Смена 1", D1, D2 - dt.timedelta(days=1))
        _block(db, emp, "Смена 1", D2, D3)
        lc.normalize_block_history(employee_store(db), emp)
        db.commit()
        assert [(r.start_date, r.end_date) for r in _blocks(db, emp)] == [(D1, D3)]
        # обрезка перекрывающего периода
        db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
        db.commit()
        _block(db, emp, "Смена 1", D1, D3)
        _block(db, emp, "Смена 2", D2, None)
        lc.normalize_block_history(employee_store(db), emp)
        db.commit()
        assert [(r.group, r.end_date) for r in _blocks(db, emp)] == [
            ("Смена 1", D2 - dt.timedelta(days=1)), ("Смена 2", None)]
    finally:
        _drop(db, emp)


def test_touch_block_same_group_paths(db):
    emp = _emp(db, schedule_group="Смена 1")
    try:
        # группа совпадает с карточкой, открытой записи нет: просто выход
        lc.touch_block(employee_store(db), emp, "Смена 1", D2, pattern={"kind": "cycle", "cycle": "3/3"})
        assert _blocks(db, emp) == []
        # карточка отстала от истории: накрывающий период уже той группы — только шаблон
        rec = _block(db, emp, "Смена 2", D1, None)
        lc.touch_block(employee_store(db), emp, "Смена 2", D2, pattern={"kind": "cycle", "cycle": "3/3"})
        db.commit()
        assert _blocks(db, emp)[0].pattern == {"kind": "cycle", "cycle": "3/3"}
        # то же без шаблона — запись не меняется
        lc.touch_block(employee_store(db), emp, "Смена 2", D3)
        db.commit()
        assert _blocks(db, emp)[0].pattern == {"kind": "cycle", "cycle": "3/3"}
        assert rec.id == _blocks(db, emp)[0].id
    finally:
        _drop(db, emp)


def test_touch_block_straddling_and_glue(db):
    emp = _emp(db, schedule_group="Смена 1")
    try:
        # накрывающий период чужой группы обрезается по дату перевода, новый период открывается
        _block(db, emp, "Смена 2", D1, D2 - dt.timedelta(days=1))
        _block(db, emp, "Смена 1", D2, None)
        lc.touch_block(employee_store(db), emp, "Смена 2", D3, pattern={"kind": "week5", "off_weekdays": [5, 6]})
        db.commit()
        assert [(r.group, r.start_date, r.end_date) for r in _blocks(db, emp)] == [
            ("Смена 2", D1, D2 - dt.timedelta(days=1)),
            ("Смена 1", D2, D3 - dt.timedelta(days=1)),
            ("Смена 2", D3, None)]
        # склейка с заполнением шаблона
        db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
        db.commit()
        _block(db, emp, "Смена 2", D1, D2 - dt.timedelta(days=1))
        lc.touch_block(employee_store(db), emp, "Смена 2", D2, pattern={"kind": "cycle", "cycle": "1/3"})
        db.commit()
        rows = _blocks(db, emp)
        assert [(r.start_date, r.end_date) for r in rows] == [(D1, None)]
        assert rows[0].pattern == {"kind": "cycle", "cycle": "1/3"}
        # склейка без шаблона — прежний шаблон сохраняется
        db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
        db.commit()
        _block(db, emp, "Смена 2", D1, D2 - dt.timedelta(days=1),
               pattern={"kind": "week5", "off_weekdays": [5, 6]})
        lc.touch_block(employee_store(db), emp, "Смена 2", D2)
        db.commit()
        rows = _blocks(db, emp)
        assert [(r.start_date, r.end_date) for r in rows] == [(D1, None)]
        assert rows[0].pattern == {"kind": "week5", "off_weekdays": [5, 6]}
        # накрывающий период чужой группы без предыдущего: обрезается, открывается новый
        db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
        db.commit()
        _block(db, emp, "Смена 1", D1, None)
        lc.touch_block(employee_store(db), emp, "Смена 2", D2)
        db.commit()
        assert [(r.group, r.end_date) for r in _blocks(db, emp)] == [
            ("Смена 1", D2 - dt.timedelta(days=1)), ("Смена 2", None)]
    finally:
        _drop(db, emp)


def test_build_pattern_fields_and_errors():
    pattern = lc.build_pattern(lc.BlockChange(group="Другие смены", kind="cycle", value="Я 10,75",
                                              cycle="1/3", anchor="2093-01-01", label="Сутки"))
    assert pattern == {"kind": "cycle", "value": "Я 10,75", "cycle": "1/3",
                       "anchor": "2093-01-01", "label": "Сутки"}
    auto = lc.build_pattern(lc.BlockChange(group="Другие смены", kind="cycle"))
    assert auto["label"] == "Цикл 3/3"                       # подпись из проверки шаблона
    with pytest.raises(Validation, match="выберите хотя бы один выходной"):
        lc.build_pattern(lc.BlockChange(group="Пятидневка", kind="week5"))


# ── use-case'ы ───────────────────────────────────────────────────────────────

def test_position_change_requires_position(db, admin):
    emp = _emp(db)
    try:
        with pytest.raises(Validation, match="Укажите новую должность"):
            lc.position_change(employee_store(db), admin, emp.id, "   ", None)
    finally:
        _drop(db, emp)


def test_block_change_guards(db, admin):
    emp = _emp(db)
    try:
        with pytest.raises(NotFound, match="Сотрудник не найден"):
            lc.block_change(employee_store(db), admin, 10 ** 9, lc.BlockChange(group="Смена 1"), None)
        with pytest.raises(Validation, match="Укажите блок графика"):
            lc.block_change(employee_store(db), admin, emp.id, lc.BlockChange(group="  "), None)
    finally:
        _drop(db, emp)


def test_dismiss_revokes_all_sessions_only_on_commit(db, app_stack, admin, monkeypatch):
    """Сбой аудита после отзыва сессий не должен оставить сотрудника без доступа."""
    emp = _emp(db)
    user = User(username="dismiss" + uuid.uuid4().hex[:10], employee_id=emp.id, password_hash="x")
    db.add(user)
    db.flush()
    tokens = [open_session(db, user, emp.id, verified_at=factor_now()) for _ in range(2)]
    db.commit()
    try:
        def broken_audit(*args, **kwargs):
            assert all(find_session(db, token) is None for token in tokens)
            raise RuntimeError("журнал недоступен")

        with monkeypatch.context() as patch:
            patch.setattr(SqlEmployeeStore, "audit", broken_audit)
            with pytest.raises(RuntimeError, match="журнал недоступен"):
                lc.dismiss(employee_store(db), admin, emp.id, D2.isoformat())

        db.expire_all()
        assert emp.active and emp.dismissed_at is None and emp.user.is_active
        assert all(find_session(db, token) is not None for token in tokens)
        with app_stack["SessionLocal"]() as other:
            saved = other.get(Employee, emp.id)
            assert saved.active and saved.dismissed_at is None and saved.user.is_active
            assert all(find_session(other, token) is not None for token in tokens)

        lc.dismiss(employee_store(db), admin, emp.id, D2.isoformat())
        with app_stack["SessionLocal"]() as other:
            saved = other.get(Employee, emp.id)
            assert not saved.active and saved.dismissed_at == D2 and not saved.user.is_active
            assert all(find_session(other, token) is None for token in tokens)
    finally:
        db.rollback()
        revoke_user_sessions(db, user.id)
        db.commit()
        _drop(db, emp, user)


def test_dismiss_without_user_releases_car(db, admin):
    emp = _emp(db)
    car = Car(number="Т" + uuid.uuid4().hex[:8].upper(), status="free", assigned_to=emp.id,
              note="взял ключ")
    db.add(car)
    db.commit()
    try:
        with pytest.raises(NotFound, match="Сотрудник не найден"):
            lc.dismiss(employee_store(db), admin, 10 ** 9, None)
        lc.dismiss(employee_store(db), admin, emp.id, D2.isoformat())
        db.expire_all()
        stored = db.get(Car, car.id)
        assert stored.assigned_to is None
        assert stored.note == "взял ключ; закрепление снято: увольнение"
    finally:
        db.execute(delete(CarHistory).where(CarHistory.car_id == car.id))
        _drop(db, emp, car)


def test_rehire_guards(db, admin):
    emp = _emp(db)
    deleted = _emp(db, deleted_at=D1)
    try:
        with pytest.raises(NotFound, match="Сотрудник не найден"):
            lc.rehire(employee_store(db), admin, 10 ** 9, None, "", None)
        with pytest.raises(Conflict, match="помечен удалённым"):
            lc.rehire(employee_store(db), admin, deleted.id, None, "", None)
    finally:
        _drop(db, emp)
        _drop(db, deleted)


def test_rehire_with_position_and_block(db, admin):
    emp = _emp(db, schedule_group="Смена 1", position="Официант")
    lc.dismiss(employee_store(db), admin, emp.id, D1.isoformat())
    try:
        lc.rehire(employee_store(db), admin, emp.id, D2.isoformat(), "Старший официант",
                  lc.BlockChange(group="Пятидневка", kind="week5", off_weekdays=[5, 6]))
        db.expire_all()
        assert emp.position == "Старший официант" and emp.schedule_group == "Пятидневка"
        positions = list(db.scalars(select(PositionHistory)
                                    .where(PositionHistory.employee_id == emp.id)))
        assert [p.position for p in positions] == ["Старший официант"]
        blocks = _blocks(db, emp)
        assert blocks[-1].group == "Пятидневка" and blocks[-1].start_date == D2
    finally:
        _drop(db, emp)


def test_rehire_without_user_block_or_position(db, admin):
    emp = _emp(db, schedule_group="")                          # без учётной записи и блока
    lc.dismiss(employee_store(db), admin, emp.id, D1.isoformat())
    db.execute(delete(BlockAssignment).where(BlockAssignment.employee_id == emp.id))
    db.commit()
    try:
        lc.rehire(employee_store(db), admin, emp.id, D2.isoformat(), "", None)
        db.expire_all()
        assert emp.active is True and emp.dismissed_at is None
        blocks = _blocks(db, emp)                              # блок по умолчанию — «Смена 1»
        assert [(b.group, b.start_date) for b in blocks] == [("Смена 1", D2)]
    finally:
        _drop(db, emp)
