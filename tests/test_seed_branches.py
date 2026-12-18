"""Ветви наполнения базы: короткое имя, восстановление настроек-правил, боевой старт
без демо-данных (свежая база в процессе), демо-кары и ночные справочники без объектов."""
from __future__ import annotations

import secrets
import uuid

import pytest
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.bootstrap import seed
from app.core.config import settings
from app.core.db import Base
from app.core.identity import User
from app.core.security import hash_password
from app.core.settings_store import Setting
from app.modules.cars.adapters.orm import Car, CarHistory
from app.modules.night.models import NightArea
from app.modules.people.models import Employee


def test_short_name():
    assert seed._short_name("Иванов Иван Иванович") == "Иванов И.И."
    assert seed._short_name("Мадонна") == "Мадонна"


def test_seed_if_empty_restores_missing_rules(db):
    key = next(iter(seed.DEFAULT_RULES))
    db.execute(delete(Setting).where(Setting.key == key))
    db.commit()
    assert seed.seed_if_empty(db) is False           # база не пустая — только правила
    assert db.get(Setting, key) is not None


def test_fill_empty_production_start(fresh_database, app_stack, monkeypatch):
    engine = create_engine(fresh_database)
    Base.metadata.create_all(engine)
    from dataclasses import asdict

    from app.core.identity import PasswordPolicyRow
    from app.core.passwords import PasswordPolicy
    with engine.begin() as con:
        con.execute(PasswordPolicyRow.__table__.insert().values(id=1, **asdict(PasswordPolicy())))
    monkeypatch.setattr(settings, "demo_seed", False)
    monkeypatch.setattr(settings, "admin_password", "корот")
    with Session(engine) as db:
        with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
            seed._fill_empty(db)
        monkeypatch.setattr(settings, "admin_password", secrets.token_hex(16))
        seed._fill_empty(db)
        users = list(db.scalars(select(User)))
        assert [u.username for u in users] == ["admin"]     # без демо-людей и демо-пароля
    engine.dispose()


def test_seed_cars_holder_and_admin_arcs(db, monkeypatch):
    emp = Employee(full_name="Сид Каров " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    db.add(User(username="t" + uuid.uuid4().hex[:10], password_hash=hash_password("пароль-123"),
                role="employee", employee_id=emp.id))
    db.commit()
    monkeypatch.setattr(seed, "CAR_LOCATIONS", ["Место сида " + uuid.uuid4().hex[:6]])
    monkeypatch.setattr(seed, "CARS_DEMO", [("1", "free", "Место сида", "Сид"),
                                            ("Т-2", "free", "Место сида", "Никого")])
    try:
        # демо-кар «1» уже есть: убираем его в СВОЕЙ транзакции, откат вернёт
        demo_one = db.scalar(select(Car).where(Car.number == "1"))
        db.execute(delete(CarHistory).where(CarHistory.car_id == demo_one.id))
        db.execute(delete(Car).where(Car.id == demo_one.id))
        db.flush()
        seed._seed_cars(db, {"Сид": emp})
        one = db.scalar(select(Car).where(Car.number == "1"))
        two = db.scalar(select(Car).where(Car.number == "Т-2"))
        assert one.assigned_to == emp.id and one.holder_user_id is not None
        assert two.holder_user_id is None                    # держателя нет в by_name
        # без администратора в базе principal — None, история пишется от system
        real_scalar = db.scalar

        def no_admin(stmt, *a, **k):
            entity = (getattr(stmt, "column_descriptions", [{}]) or [{}])[0].get("entity")
            return None if entity is User else real_scalar(stmt, *a, **k)

        monkeypatch.setattr(db, "scalar", no_admin)
        monkeypatch.setattr(seed, "CAR_LOCATIONS", ["Место сида 2 " + uuid.uuid4().hex[:6]])
        monkeypatch.setattr(seed, "CARS_DEMO", [("Т-3", "free", "Место сида 2", None)])
        seed._seed_cars(db, {})
        assert db.scalar(select(Car).where(Car.number == "Т-3")) is not None
    finally:
        db.rollback()
        db.execute(delete(User).where(User.employee_id == emp.id))
        db.execute(delete(Employee).where(Employee.id == emp.id))
        db.commit()


def test_seed_night_dirs_without_villas(fresh_database, app_stack, monkeypatch):
    engine = create_engine(fresh_database)
    Base.metadata.create_all(engine)
    from dataclasses import asdict

    from app.core.identity import PasswordPolicyRow
    from app.core.passwords import PasswordPolicy
    with engine.begin() as con:
        con.execute(PasswordPolicyRow.__table__.insert().values(id=1, **asdict(PasswordPolicy())))
    real_scalar = Session.scalar

    def no_areas(self, stmt, *a, **k):
        entity = (getattr(stmt, "column_descriptions", [{}]) or [{}])[-1].get("entity")
        return None if entity is NightArea else real_scalar(self, stmt, *a, **k)

    monkeypatch.setattr(Session, "scalar", no_areas)
    with Session(engine) as db:
        seed._seed_night_dirs(db)     # объектов «нет» — особенности вилл пропущены
    monkeypatch.setattr(Session, "scalar", real_scalar)
    engine.dispose()
