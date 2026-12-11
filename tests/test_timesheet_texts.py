"""Тексты движка (timesheet/application/texts.py): флаги, причины, нарушения конфигурации
и типизированные ошибки. Чистые функции — без базы."""
from __future__ import annotations

import datetime as dt

from app.modules.timesheet.application import texts
from app.modules.timesheet.application.errors import ApplicationError
from app.modules.timesheet.domain.codes_registry import flag_codes as F
from app.modules.timesheet.domain.codes_registry import reason_codes as R
from app.modules.timesheet.domain.types.errors import (
    ConfigError,
    InvariantViolationError,
    UnknownTimesheetValueError,
)

TZ = "Europe/Moscow"


def test_hm_and_local_hm_edges():
    assert texts.local_hm(None, TZ) == "—"
    assert texts.local_hm("2026-12-06T10:30:00+03:00", TZ) == "10:30"
    assert texts.local_hm(dt.datetime(2026, 12, 6, 7, 30, tzinfo=dt.UTC), TZ) == "10:30"


def test_hours_text_matches_tabel_notation():
    assert texts.hours_text(720) == "12"
    assert texts.hours_text(645) == "10,75"


def test_segments_text_empty_and_filled():
    assert texts._segments_text([], TZ) == "—"
    spans = [(dt.datetime(2026, 12, 6, 8, 0, tzinfo=dt.UTC),
              dt.datetime(2026, 12, 6, 12, 0, tzinfo=dt.UTC))]
    assert texts._segments_text(spans, TZ) == "11:00–15:00"
    hint = texts.flag_hint(F.OFF_SHIFT_ATTENDANCE,
                           {"shift_segments": spans, "absence_intervals": []}, TZ)
    assert hint == "Смена: 11:00–15:00; отсутствия: —"


def test_flag_text_unknown_code_is_code_itself():
    assert texts.flag_text("НЕВЕДОМЫЙ", {}, TZ) == "НЕВЕДОМЫЙ"


def test_late_flag_text_when_employee_did_not_arrive():
    expected = dt.datetime(2026, 12, 6, 7, 30, tzinfo=dt.UTC)
    assert texts.flag_text(F.LATE, {"expected_at": expected, "actual_at": None}, TZ) == (
        "Ожидался в 10:30 — не пришёл"
    )


def test_reason_texts_of_every_code():
    assert texts.reason_text(R.CODE_PLACED, {"tariff": "ДЯ", "minutes": 180,
                                             "source_day": "01.11", "placed_day": "02.11"}) == \
        "Код перенесён в день: ДЯ 3 из 01.11 в 02.11"
    assert "погашено 2 ч" in texts.reason_text(R.CODE_CUT, {"tariff": "ДЯ", "taken_minutes": 120,
                                                            "source_day": "01.11", "paid_minutes": 120})
    assert "→ 1.5 ч банка" in texts.reason_text(R.UNPAID_CREDITED, {
        "day": "01.11", "tariff": "ДЯ", "taken_minutes": 120, "credited_minutes": 90})
    assert texts.reason_text(R.BANK_APPLIED, {"used": 60}) == "Недостача погашена банком: 1 ч"
    assert "(01.11)" in texts.reason_text(R.NO_RECEIVER, {"tariff": "ДЯ", "minutes": 60,
                                                          "source_day": "01.11"})
    assert "0.5 ч" in texts.reason_text(R.RESIDUAL_CARRIED, {"residual_minutes": 30})
    assert "60 → 120 мин (шаг 60 → 30)" in texts.reason_text(
        R.OPENING_ROUNDED, {"before_minutes": 60, "after_minutes": 120,
                            "old_step_minutes": 60, "new_step_minutes": 30})
    assert "план 8 → 12 ч (источник: код)" in texts.reason_text(
        R.PLAN_EQUALS_FACT, {"plan_before": 480, "plan_after": 720, "policy": "код"})


def test_date_and_scope_text_edges():
    assert texts._date(None) == "—"
    assert texts._date("2026-12-06") == "06.12.2026"
    assert texts._date("не дата") == "не дата"
    assert texts._scope_text({}) == "—"


def test_config_violation_window_texts():
    assert "неканоничен" in texts.config_violation_text(
        "CHK-WINDOW-KEY", {"value": "Я 10.75", "reason": "non_canonical_format"})
    assert "план 12 ч при окне 8 ч" in texts.config_violation_text(
        "CHK-WINDOW-PLAN", {"value": "Я 12", "plan_minutes": 720, "window_length": 480})
    assert "08:00–06:00" in texts.config_violation_text(
        "CHK-WINDOW-BOUNDS", {"value": "Я 8", "start_minute": 480, "end_minute": 360})
    assert "граница категории «X» — 07:00 не кратна" in texts.config_violation_text(
        "CHK-GRID", {"kind": "category", "value": "X", "minute": 420})


def test_config_violation_cover_codes_weights():
    text = texts.config_violation_text("CHK-CATEGORIES-COVER",
                                       {"holes": [0, 60], "overlaps": [120]})
    assert "не покрыто: 00:00, 01:00" in text and "пересечение: 02:00" in text
    assert texts.config_violation_text("CHK-CATEGORIES-COVER", {})[
        -len("дыр и пересечений"):] == "дыр и пересечений"
    assert "нужен код «ДЯ2»" in texts.config_violation_text(
        "CHK-CODES-EXIST", {"category": "Двойные", "weight": 2, "expected_code": "ДЯ2"})
    text = texts.config_violation_text("CHK-CASCADE-FULL", {"missing": ["ДЯ"], "duplicates": ["ДН"],
                                                            "unknown": ["Х"]})
    assert "не хватает: ДЯ" in text and "повторяются: ДН" in text and "нет в таблице весов: Х" in text
    assert text.count(";") == 2
    assert "порядок размещения" in texts.config_violation_text("CHK-PLACEMENT-FULL", {})
    assert "«ДЯ» = 0 — нужно целое" in texts.config_violation_text(
        "CHK-WEIGHTS-POSITIVE", {"code": "ДЯ", "weight": 0})


def test_config_violation_step_defaults_modifiers():
    assert "Допустимые целые значения" in texts.config_violation_text(
        "CHK-STEP-DIVIDES-60", {"step_minutes": 7})
    assert "сотых долях часа" in texts.config_violation_text(
        "CHK-STEP-REPRESENTABLE", {"step_minutes": 7})
    assert "«План=Факт» (получено 'может быть')" in texts.config_violation_text(
        "CHK-DEFAULTS", {"modifier": "plan_equals_fact", "value": "может быть"})
    assert "задайте глобальное значение" in texts.config_violation_text(
        "CHK-DEFAULTS", {"modifier": "pays_overtime"})
    assert "группы нет в справочнике" in texts.config_violation_text(
        "CHK-MODIFIER-SCOPE", {"reason": "unknown_group"})
    scoped = texts.config_violation_text(
        "CHK-MODIFIER-SCOPE", {"reason": "unknown_group",
                               "entry": {"group": "Смена 1", "day": "2026-12-06"}})
    assert "— группа «Смена 1», 06.12.2026" in scoped
    assert "допустимые значения «да»/«нет»/«авто»" in texts.config_violation_text(
        "CHK-MODIFIER-TYPE", {"name": "plan_equals_fact", "value": "быть"})
    assert "допустимые значения «да»/«нет»" in texts.config_violation_text(
        "CHK-MODIFIER-TYPE", {"name": "pays_overtime", "value": "быть"})


def test_error_text_of_remaining_types():
    assert texts.error_text(UnknownTimesheetValueError("Я 25")) == \
        "Для значения Табеля «Я 25» нет рабочего окна. Добавьте его в настройках кодов Табеля."
    assert texts.error_text(InvariantViolationError("INV-X")) == \
        "Расчёт не завершился. Повторите расчёт или обратитесь к администратору."
    broken = ConfigError([("CHK-WEIGHTS-POSITIVE", {"code": "ДЯ", "weight": -1})])
    assert texts.error_text(broken).startswith("Ошибка настроек: Некорректный вес кода УТ")

    class Unknown(ApplicationError):
        code = "ЧЕГО-ТО-НЕТ"

    assert texts.error_text(Unknown("сырой текст")) == "сырой текст"
