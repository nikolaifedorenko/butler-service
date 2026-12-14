"""Ветви рендера заявлений (docs/application/doc_render.py): числа прописью
(отрицательные, ноль, тысячи с остатком и без, сотни, десятки), некорректный код
вида в сохранении бланка, нечисловые часы в плейсхолдерах, значения без extra."""
from __future__ import annotations

import datetime as dt

import pytest

from app.modules.docs.adapters.templates import DocumentFiles
from app.modules.docs.application import doc_render as dr
from app.modules.docs.ports.statements import EmployeeDetails


def test_number_to_words_branches():
    assert dr.number_to_words(-5) == "минус пять"
    assert dr.number_to_words(0) == "ноль"
    assert dr.number_to_words(1000) == "один тысяч"
    assert dr.number_to_words(1001) == "один тысяч один"
    assert dr.number_to_words(525) == "пятьсот двадцать пять"
    assert dr.number_to_words(20) == "двадцать"
    assert dr.number_to_words(7) == "семь"


def test_save_template_rejects_bad_code():
    with pytest.raises(ValueError, match="Некорректный код"):
        DocumentFiles().save("ПЛОХОЙ КОД", b"data")


def _employee() -> EmployeeDetails:
    return EmployeeDetails(
        id=1, full_name="Тестов Тест Тестович", short_name="", full_name_genitive="", position="",
        phone="", telegram="", email="", tab_number="", schedule_group="", emergency_name="",
        emergency_phone="", nationality="", subdivision="", department_name="Приём гостей",
    )


def test_build_values_with_bad_hours():
    values = dr.build_values(_employee(), dt.date(2029, 1, 10), dt.date(2029, 1, 12),
                             extra={"hours": "много"})
    assert values["hours"] == "0"
    assert values["hours_word"] == ""


def test_build_values_without_extra():
    values = dr.build_values(_employee(), dt.date(2029, 1, 10), dt.date(2029, 1, 12))
    assert values["company"] == "" and values["from_time"] == "" and values["hours"] == "0"
    assert values["department"] == "Приём гостей"
    assert "intervals" not in values
