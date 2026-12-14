"""Выделенные хелперы демо-сида: коды отсутствий (включая конец февраля), поиск дня
«отпросился», демо-отметки (прошлые дни с переработками и примечаниями, будущая смена,
ручной шаблон, битый цикл, ручная строка Табеля, аномалии Фёдорова и Смирнова).
Всё в одной транзакции — откат убирает всё."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select

from app.bootstrap import seed
from app.core.time import from_local
from app.modules.people.application import Employee
from app.modules.timesheet.application.base_schedule import save_base_config
from app.modules.timesheet.application.catalog import (
    BlockAssignment,
    Punch,
    TabelDay,
)
from app.modules.timesheet.composition import schedule_config
from app.modules.timesheet.domain.settings.defaults import default_settings


class _Rnd:
    """Детерминированный генератор: опоздание в допуске, переработка ≥45 мин с примечанием."""

    def randint(self, a: int, b: int) -> int:
        return (a + b) // 2

    def random(self) -> float:
        return 0.6

    def choice(self, seq):
        return seq[-2] if len(seq) > 1 else seq[0]


def _emp(db, name: str, pattern: dict, start: dt.date) -> Employee:
    emp = Employee(full_name=name + " " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    db.add(BlockAssignment(employee_id=emp.id, group="Смена 1", start_date=start,
                           end_date=None, pattern=pattern))
    db.flush()
    return emp


def test_seed_absence_codes_branches(db):
    emp = _emp(db, "Абсент", {}, dt.date(2093, 1, 1))
    defaults = default_settings()
    today = dt.date(2093, 2, 25)
    seed._seed_absence_codes(db, emp, 25, 27, "ОТ", "приказ", defaults, today)
    seed._seed_absence_codes(db, emp, 25, 25, "ХХХ", "код без политики", defaults, today)
    seed._seed_absence_codes(db, emp, 25, 25, "Я", "код с часами", defaults, today)
    seed._seed_absence_codes(db, emp, 28, 30, "Б", "февраль не бесконечен", defaults, today)
    db.flush()
    rows = list(db.scalars(select(TabelDay).where(TabelDay.employee_id == emp.id)))
    assert [(r.date, r.code) for r in rows] == [
        (dt.date(2093, 2, 25), "ОТ"), (dt.date(2093, 2, 26), "ОТ"), (dt.date(2093, 2, 27), "ОТ"),
        (dt.date(2093, 2, 28), "Б")]                                  # 29–30 февраля пропущены
    db.rollback()


def test_find_away_day_with_and_without_working_days(db):
    emp = _emp(db, "Отушкин", {}, dt.date(2093, 1, 1))
    today = dt.date(2093, 4, 10)
    assert seed._find_away_day(db, emp, today) == today - dt.timedelta(days=11)   # 8 шагов назад от today−3
    db.add(TabelDay(employee_id=emp.id, date=today - dt.timedelta(days=3),
                    code="Я", plan_minutes=720))
    db.flush()
    assert seed._find_away_day(db, emp, today) == today - dt.timedelta(days=3)    # рабочий день найден сразу
    db.rollback()


def test_add_demo_punch_skips_future(db):
    emp = _emp(db, "Панчер", {}, dt.date(2093, 1, 1))
    now = from_local(dt.datetime(2093, 4, 5, 12, 0))
    seed._add_demo_punch(db, emp.id, from_local(dt.datetime(2093, 4, 5, 18, 0)), "IN",
                         now=now, rnd=_Rnd())
    seed._add_demo_punch(db, emp.id, from_local(dt.datetime(2093, 4, 5, 8, 0)), "OUT", "заметка",
                         now=now, rnd=_Rnd())
    db.flush()
    rows = list(db.scalars(select(Punch).where(Punch.employee_id == emp.id)))
    assert [(r.kind, r.note) for r in rows] == [("OUT", "заметка")]  # будущая отметка не записана
    db.rollback()


def test_seed_demo_punches_during_shift(db):
    today = dt.date(2093, 4, 6)
    worker = _emp(db, "Дневной", {"kind": "week5", "value": "Я 12", "off_weekdays": [6]}, today)
    defaults = default_settings()
    start = seed.local_midnight(today) + dt.timedelta(minutes=defaults.windows["Я 12"].start_minute)
    seed._seed_demo_punches(db, [worker], today, today, start + dt.timedelta(hours=1),
                            {}, None, {}, defaults, _Rnd(), [])
    db.flush()
    marks = list(db.scalars(select(Punch).where(Punch.employee_id == worker.id)))
    assert [mark.kind for mark in marks] == ["IN"]


def test_seed_demo_punches_all_branches(db):
    today = dt.date(2093, 4, 6)
    acc_start = today - dt.timedelta(days=4)
    save_base_config(schedule_config(db), {"cycle": "2/2", "anchor": acc_start.isoformat(),
                          "groups": {"Смена 1": {"value": "Я 12"}}})
    works_pat = {"kind": "week5", "value": "Я 12", "off_weekdays": [7]}   # 7 — нет такого дня: работаем всегда
    worker = _emp(db, "Работник", works_pat, acc_start)
    manual = _emp(db, "Ручник", {"kind": "manual", "value": "Я 12"}, acc_start)
    bad = _emp(db, "Ломаный", {"kind": "base"}, acc_start)
    fedorov = _emp(db, "Фёдоров Демо", works_pat, acc_start)
    smirnov = _emp(db, "Смирнов Демо", works_pat, acc_start)
    # ручная строка Табеля (отпуск) у работника сегодня — день «не рабочий»
    db.add(TabelDay(employee_id=worker.id, date=today, code="ОТ", source="manual"))
    db.flush()
    absence_rows = {(r.employee_id, r.date): r for r in
                    db.scalars(select(TabelDay).where(TabelDay.source == "manual"))}
    now = from_local(dt.datetime.combine(today, dt.time(6, 0)))    # сегодняшняя смена не наступила
    ot = ["Работал сверх плана"]
    seed._seed_demo_punches(db, [worker, manual, bad, fedorov, smirnov], acc_start, today, now,
                            {"cycle": "х", "anchor": acc_start.isoformat(), "groups": {}}, None,
                            absence_rows, default_settings(), _Rnd(), ot)
    db.flush()

    def marks(emp: Employee) -> dict[dt.date, list[tuple[str, str]]]:
        out: dict[dt.date, list[tuple[str, str]]] = {}
        for p in db.scalars(select(Punch).where(Punch.employee_id == emp.id)
                            .order_by(Punch.ts)):
            out.setdefault(p.ts.date(), []).append((p.kind, p.note or ""))
        return out

    days = {acc_start + dt.timedelta(days=i) for i in range(4)}    # всё, кроме сегодня
    got = marks(worker)
    assert set(got) == days
    assert [k for k, _ in got[acc_start]] == ["IN", "OUT"]
    assert any("Работал сверх плана" in n for _, n in got[acc_start])   # переработка с примечанием
    assert marks(manual) == {}                           # ручной шаблон: генерации нет
    assert marks(bad) == {}                              # битый цикл: день не рабочий
    fed = marks(fedorov)
    assert set(fed) == days
    assert [k for k, _ in fed[acc_start]] == ["IN"]      # уход «забыт» (удалён)
    smi = marks(smirnov)
    assert set(smi) == days - {today - dt.timedelta(days=2)}        # «не пришёл»: день стёрт
    db.rollback()
