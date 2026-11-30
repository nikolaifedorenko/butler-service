"""BankPort (2.6, v7.1/R37): остаток и шаг из закрытия предыдущего периода цепочки.
При отсутствии закрытия opening(P) возвращает None. Начальное значение для первого
периода задаётся корректировкой OPENING_SEED (ядро маркер не интерпретирует).
adjustments(P) — только корректировки своего периода (Adjustment.period = P).

Предыдущий период цепочки — закрытие, которое кончается накануне P.start, а не
«предыдущий период гранулярности P»: на смене гранулярности (R36) они расходятся —
после month → half_month закрытия с началом 16-го нет, после half_month → month
строка с началом 1-го — это первая половина, а банк несёт вторая."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.types.entities import Adjustment, OpeningBank, Period
from ._db import emp_pk
from .orm import BankAdjustment, PeriodClosing

OPENING_SEED = "OPENING_SEED"          # маркер посева (v7.1/R37); ядро его не видит


def _minutes(hours: float) -> int:
    return int(round((hours or 0.0) * 60))


class SqlBankAdapter:
    def __init__(self, db: Session) -> None:
        self.db = db

    def opening(self, employee_id: str, period: Period) -> OpeningBank | None:
        row = previous_closing(self.db, emp_pk(employee_id), period)
        return OpeningBank(row.closing_bank_minutes, row.step_minutes) if row is not None else None

    def adjustments(self, employee_id: str, period: Period) -> list[Adjustment]:
        rows = self.db.scalars(select(BankAdjustment).where(
            BankAdjustment.employee_id == emp_pk(employee_id),
            BankAdjustment.effective_date >= period.start,
            BankAdjustment.effective_date <= period.end).order_by(BankAdjustment.id))
        return [Adjustment(_minutes(r.hours), period, r.reason_code or "manual", r.note or None)
                for r in rows]


def previous_closing(db: Session, emp: int, period: Period) -> PeriodClosing | None:
    """Закрытие, смежное с периодом слева (period_end = накануне period.start)."""
    return db.scalar(select(PeriodClosing).where(
        PeriodClosing.employee_id == emp,
        PeriodClosing.period_end == period.start - dt.timedelta(days=1))
        .order_by(PeriodClosing.period_start.desc()).limit(1))


def opening_seed_set(db: Session, employee_id: str, period: Period) -> bool:
    """Признак PeriodState.opening_bank_set: для периода внесена посевающая корректировка
    (в том числе на нулевую сумму — «задано ≠ ноль по умолчанию», R26/R37)."""
    row = db.scalar(select(BankAdjustment.id).where(
        BankAdjustment.employee_id == emp_pk(employee_id),
        BankAdjustment.reason_code == OPENING_SEED,
        BankAdjustment.effective_date >= period.start,
        BankAdjustment.effective_date <= period.end).limit(1))
    return row is not None
