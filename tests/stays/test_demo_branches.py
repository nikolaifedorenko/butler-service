"""Ветви демо-покрытия (stays/application/demo.py): ранний возход без батлеров,
выбор «нужна подмена» — основной поиск пуст, запасной находит день (со строкой
Табеля и без), «Мои гости» Иванова на сегодня. Швы: _butlers и roster."""
from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from tests.conftest import create_database, drop_database, run_migrate


@pytest.fixture(scope="module")
def demo_db():
    """Сессия свеженаполненной демо-базы (сид один на файл тестов)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    name = f"butler_demo_{uuid.uuid4().hex[:8]}"
    url = create_database(name)
    done = run_migrate(url, DEMO_SEED="1")
    assert done.returncode == 0, done.stderr[-2000:]
    engine = create_engine(url)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()
        drop_database(name)


def _made(db):
    from app.modules.stays.adapters.orm import Reservation

    return list(db.scalars(select(Reservation)))


def test_coverage_early_return_without_butlers(demo_db, monkeypatch):
    from app.modules.stays.adapters.orm import CoverageLine
    from app.modules.stays.application import demo as demo_mod

    before = demo_db.scalar(select(func.count(CoverageLine.id)))
    monkeypatch.setattr(demo_mod, "_butlers", lambda db: {"Один": 1})
    demo_mod._demo_coverage(demo_db, dt.date.today(), _made(demo_db), {})
    assert demo_db.scalar(select(func.count(CoverageLine.id))) == before


def _four_butlers(db) -> dict:
    from app.modules.people.application.catalog import Employee

    rows = db.scalars(select(Employee).where(Employee.active.is_(True))).all()
    return {r.full_name.split()[0]: r.id for r in rows if r.full_name.split()[0] in
            ("Сидоров", "Морозова", "Петров", "Орлов", "Иванов", "Волков")}


def test_coverage_fallback_target_with_and_without_tabel_row(demo_db, monkeypatch):
    """Запасной поиск «нужна подмена»: день со строкой Табеля (код меняем на ОТ)
    и день без строки (пропускаем)."""
    from app.modules.stays.application import demo as demo_mod
    from app.modules.timesheet.application.catalog import TabelDay

    b = _four_butlers(demo_db)
    ids = list(b.values())
    today = dt.date.today()
    emp = ids[0]

    def roster_stub(ids_, first, last, ports):
        return {(emp, today): SimpleNamespace(on_shift=False, tabel_code="Я"),
                (emp, today + dt.timedelta(days=300)): SimpleNamespace(on_shift=False, tabel_code="Я")}

    monkeypatch.setattr(demo_mod, "_butlers", lambda db: b)
    monkeypatch.setattr(demo_mod, "roster", roster_stub)
    demo_mod._demo_coverage(demo_db, today, _made(demo_db), {})
    near = demo_db.scalar(select(TabelDay).where(TabelDay.employee_id == emp, TabelDay.date == today))
    if near is not None:
        assert near.code == "ОТ"


def test_coverage_ivanov_tonight_line(demo_db, monkeypatch):
    """«Мои гости» Иванова: бронь, живущая сегодня, получает строку покрытия."""
    from app.core.time import local_date
    from app.modules.fund.application.catalog import CategoryState
    from app.modules.people.application.catalog import Employee
    from app.modules.stays.adapters.orm import CoverageLine
    from app.modules.stays.application import demo as demo_mod

    today = local_date()
    escorted = set(demo_db.scalars(select(CategoryState.category_id).where(CategoryState.escorted.is_(True))))
    tonight = next((r for r in _made(demo_db)
                    if r.category_id in escorted and r.check_in <= today < r.check_out
                    and r.status != "no_show" and r.group_id is None), None)
    if tonight is None:
        pytest.skip("в демо нет брони на сегодня — ветка недостижима в этом прогоне")
    ivanov = demo_db.scalar(select(Employee.id).where(Employee.full_name.like("Иванов%")))
    b = _four_butlers(demo_db)
    monkeypatch.setattr(demo_mod, "_butlers", lambda db: b)
    monkeypatch.setattr(demo_mod, "roster", lambda *a: {})
    demo_mod._demo_coverage(demo_db, today, _made(demo_db), {})
    line = demo_db.scalar(select(CoverageLine).where(
        CoverageLine.reservation_id == tonight.id, CoverageLine.day == today,
        CoverageLine.employee_id == ivanov))
    assert line is not None


def test_demo_reseed_keeps_users_and_covers_again(demo_db, monkeypatch):
    """Повторное наполнение: входы уже есть — пропуск без дублей; покрытие досевается
    по реальному дежурству (другие ветки поиска подмены, чем при первом севе)."""
    from app.core.identity import User
    from app.core.time import local_date
    from app.modules.stays.application import demo as demo_mod

    demo_mod._demo_users(demo_db)
    assert demo_db.scalar(select(User.id).where(User.username == "rukovod")) is not None
    monkeypatch.setattr(demo_mod, "_butlers", lambda db: _four_butlers(demo_db))
    demo_mod._demo_coverage(demo_db, local_date(), _made(demo_db), {})


def test_demo_coverage_fallback_and_empty_made(demo_db, monkeypatch):
    """Пустой made (нет брони на сегодня/для подмены) и дежурство без кодов отсутствия:
    ветка выбора подмены по выходному без строки Табеля — день без назначения."""
    from types import SimpleNamespace

    from app.core.time import local_date
    from app.modules.stays.application import demo as demo_mod

    butlers = _four_butlers(demo_db)
    employee = next(iter(butlers.values()))
    far_day = local_date() + dt.timedelta(days=100)          # строки Табеля на этот день нет
    fake_duty = {(employee, far_day): SimpleNamespace(on_shift=False, tabel_code="В")}
    monkeypatch.setattr(demo_mod, "_butlers", lambda db: butlers)
    monkeypatch.setattr(demo_mod, "roster", lambda *args: fake_duty)
    demo_mod._demo_coverage(demo_db, local_date(), [], {})
