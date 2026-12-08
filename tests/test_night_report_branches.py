"""Ветви отчёта смены (night/application/night.py): идемпотентное создание, создание
без раздела электрокаров, перехваты областей в карточке отчёта.

Ветвь «статус секции вне free|taken|done» (zones_progress) недостижима по
построению: словарь статусов секций — ровно эти три значения — остаётся защитной."""
from __future__ import annotations

import datetime as dt

from app.modules.night.application import night


def test_ensure_report_returns_existing_report(db, open_shift):
    """Идемпотентность: отчёт за смену уже есть — возвращается тот же экземпляр."""
    with open_shift() as rep:
        again = night.ensure_report(db, rep.date)
        assert again is not None and again.id == rep.id


def test_ensure_report_without_cars_step(db):
    """Создание отчёта без раздела электрокаров (cars_step=False)."""
    day = dt.date.today() - dt.timedelta(days=45)
    rep = night.ensure_report(db, day, cars_step=False)
    assert rep is not None
    assert all(section.category != "cars" for section in rep.areas)


def test_car_checks_list_interceptions_with_missing_area(db, open_shift):
    """Перехваты в карточке: область своего отчёта — по имени, чужая — «область #id»."""
    from sqlalchemy import delete

    from app.modules.night.adapters.orm import NightInterception

    with open_shift() as rep:
        other = night.ensure_report(db, rep.date - dt.timedelta(days=46))
        own_section = sorted(rep.areas, key=lambda s: s.id)[0]
        foreign_section = sorted(other.areas, key=lambda s: s.id)[0]
        db.add_all([
            NightInterception(report_id=rep.id, section_id=own_section.id,
                              from_user_name="Иванов", to_user_name="Петров"),
            NightInterception(report_id=rep.id, section_id=foreign_section.id),
        ])
        db.commit()
        try:
            _cars, interceptions = night.car_checks_of(db, rep)
            assert [(x["area_name"], x["from_user_name"], x["to_user_name"]) for x in interceptions] == [
                (own_section.name, "Иванов", "Петров"),
                (f"область #{foreign_section.id}", "", ""),
            ]
        finally:
            db.execute(delete(NightInterception).where(NightInterception.report_id == rep.id))
            db.commit()
