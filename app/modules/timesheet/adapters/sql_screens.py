"""Пакетное чтение экранов рабочего времени. На границу выходят только значения."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.permissions import principal_permissions
from app.core.time import local_date
from app.modules.people.application import employed_on, group_index, normalize_group
from app.modules.people.models import Employee, EmploymentPeriod

from ..domain.types.entities import Period
from ..ports.engine import EnginePorts
from ..ports.records import Employee as EmployeeRecord
from ..ports.screens import Absence, Cell, Colors, Contact, EmployeeBrief, Kind, Shift
from .factory import build_ports
from .orm import DoublePayDay, ScheduleAbsence, ScheduleShift, ShiftType, TabelDay
from .sql_settings import base_version


def period_employees(db: Session, first: dt.date, last: dt.date,
                     ids: list[int] | None = None, *, for_update: bool = False) -> list[Employee]:
    """Сотрудники, трудоустроенные хотя бы один день периода (R35: периоды вне
    трудоустройства не показываются)."""
    q = select(Employee).where(Employee.deleted_at.is_(None))
    if ids:
        q = q.where(Employee.id.in_(ids))
    if for_update:
        q = q.order_by(Employee.id).with_for_update().execution_options(populate_existing=True)
    emps = list(db.scalars(q))
    periods: dict[int, list] = {}
    for p in db.scalars(select(EmploymentPeriod).where(EmploymentPeriod.employee_id.in_(
            [e.id for e in emps]))):
        periods.setdefault(p.employee_id, []).append(p)

    def visible(e: Employee) -> bool:
        recs = periods.get(e.id)
        if not recs:
            return e.active
        # Форму с any(genexpr) не используем: coverage.py не записывает вход в genexpr,
        # ветвь «ни один день не подошёл» осталась бы непокрытой.
        for i in range((last - first).days + 1):  # noqa: SIM110
            if employed_on(recs, first + dt.timedelta(days=i)):
                return True
        return False

    out = [e for e in emps if visible(e)]
    out.sort(key=lambda e: (group_index(normalize_group(e.schedule_group)), e.full_name))
    return out


def emp_brief(e: EmployeeRecord) -> EmployeeBrief:
    return {"id": e.id, "full_name": e.full_name, "short_name": e.display_name,
            "position": e.position or "", "group": normalize_group(e.schedule_group) or "Другие смены",
            "color": e.group_color, "tab_number": e.tab_number or ""}


def color_lookups(db: Session) -> Colors:
    """Словари для раскраски ячеек план/факт: (рабочие виды словаря «Смены и
    отсутствия» по окну (start,end), цвета кодов Табеля из presentation настроек).
    Один источник для Графика, Факта-Ганта и печатных форм (цвета отсутствий берём из кодов Табеля: связка «вид → код» удалена)."""

    work_types: dict[tuple[str, str], Kind] = {}
    for x in db.scalars(select(ShiftType).order_by(ShiftType.id)):
        if x.kind == "work":
            work_types.setdefault((x.start_time, x.end_time), Kind(x.color, x.doc_type))
    return work_types, day_code_colors(db)


def day_code_colors(db: Session) -> dict[str, str]:
    """Цвета кодов Табеля — блок presentation версии справочников (данные приложения;
    домен цветов не знает, 2.4). Общий источник Табеля и Графика: пустой словарь —
    потребители берут свою подстраховку."""
    ver = base_version(db, local_date())
    if ver is None:
        return {}
    rows = ver.payload.get("day_code_policy") or {}
    return {code: row["color"] for code, row in rows.items()
            if isinstance(row, dict) and row.get("color")}


def day_code_rows(db: Session, day: dt.date | None = None) -> dict[str, dict]:
    """Строки CFG-DAY-CODES действующей версии справочников — данные приложения.

    Домен читает их как `Settings.day_code_policy`, но HTTP-слою список нужен там,
    где домен не участвует: редактор словаря смен проверяет, что «код в табеле»
    существует, health-панель сверяет два справочника
    (APP-SHIFT-CODE / APP-CODE-NO-SHIFT). Порядок — как в payload версии: тот же,
    что видит экран «Коды Табеля».

    Пустой словарь означает «действующей версии ещё нет» (свежая база до bootstrap),
    а не «кодов нет»: вызывающий код в этом случае проверку пропускает.
    """

    from .sql_settings import base_version

    ver = base_version(db, day or local_date())
    if ver is None:
        return {}
    raw = ver.payload.get("day_code_policy") or {}
    out: dict[str, dict] = {}
    for code, row in raw.items():
        if not isinstance(row, dict):
            continue
        out[str(code)] = {"code": str(code), "title": str(row.get("title") or ""),
                          "carries_hours": bool(row.get("carries_hours")),
                          "accepts_ut": bool(row.get("accepts_ut")),
                          "counts_in_ut": bool(row.get("counts_in_ut")),
                          # режим отметок и шаблон заявления — атрибуты карточки кода
                          # Отсутствующий ключ в старой
                          # версии = разрешение (RUL-ALL-MARKS-COUNTED), заявления нет.
                          "punch_in": bool(row.get("punch_in", True)),
                          "punch_out": bool(row.get("punch_out", True)),
                          "doc_type": str(row.get("doc_type") or "")}
    return out



class SqlScreenReader:
    def __init__(self, db: Session) -> None:
        self.db = db

    def engine(self, principal: Principal, now: dt.datetime) -> EnginePorts:
        return build_ports(self.db, now, getattr(principal, "name", ""))

    def permissions(self, principal: Principal) -> set[str]:
        return principal_permissions(self.db, principal)

    def employee(self, employee_id: int) -> EmployeeBrief | None:
        emp = self.db.get(Employee, employee_id)
        return emp_brief(emp) if emp else None

    def employees(self, first: dt.date, last: dt.date) -> list[EmployeeBrief]:
        return [emp_brief(e) for e in period_employees(self.db, first, last)]

    def contacts(self, ids: list[int]) -> dict[str, Contact]:
        return {str(e.id): {**emp_brief(e), "phone": e.phone or "", "telegram": e.telegram or ""}
                for e in self.db.scalars(select(Employee).where(Employee.id.in_(ids)))} if ids else {}

    def cells(self, ids: list[int], period: Period) -> dict[tuple[int, dt.date], Cell]:
        query = select(TabelDay).where(TabelDay.employee_id.in_(ids), TabelDay.date >= period.start,
                                       TabelDay.date <= period.end)
        return {(r.employee_id, r.date): Cell(r.employee_id, r.date, r.code, r.plan_minutes, r.source, r.note)
                for r in self.db.scalars(query)} if ids else {}

    def shifts(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> list[Shift]:
        query = select(ScheduleShift).where(
            ScheduleShift.employee_id.in_(ids), ScheduleShift.start_utc < hi,
            ScheduleShift.end_utc > lo).order_by(ScheduleShift.start_utc)
        return [Shift(r.id, r.source, r.employee_id, r.date, r.start_utc, r.end_utc) for r in self.db.scalars(query)] if ids else []

    def absences(self, ids: list[int], lo: dt.datetime, hi: dt.datetime) -> list[Absence]:
        query = select(ScheduleAbsence).where(
            ScheduleAbsence.employee_id.in_(ids), ScheduleAbsence.start_utc < hi, ScheduleAbsence.end_utc > lo)
        return [Absence(r.employee_id, r.start_utc, r.end_utc, r.kind_id)
                for r in self.db.scalars(query)] if ids else []

    def kinds(self, absences: list[Absence]) -> dict[int, Kind]:
        query = select(ShiftType).where(ShiftType.id.in_({a.kind_id for a in absences if a.kind_id}))
        return {k.id: Kind(k.color, k.doc_type) for k in self.db.scalars(query)} if absences else {}

    def colors(self) -> Colors:
        return color_lookups(self.db)

    def code_titles(self) -> dict[str, str]:
        version = base_version(self.db, local_date())
        payload = version.payload if version else {}
        return {code: row.get("title", "") for code, row in payload.get("day_code_policy", {}).items()}

    def code_colors(self) -> dict[str, str]:
        return day_code_colors(self.db)

    def code_documents(self) -> dict[str, str]:
        return {code: row["doc_type"] for code, row in day_code_rows(self.db).items()}

    def double_days(self, start: dt.date, end: dt.date) -> list[tuple[dt.date, str]]:
        rows = self.db.scalars(select(DoublePayDay).where(DoublePayDay.date >= start, DoublePayDay.date <= end))
        return [(row.date, row.scope) for row in rows]
