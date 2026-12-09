"""Ветви корректировок банка (timesheet/application/bank_entries.py): автор с карточкой
— отображаемое имя сотрудника."""
from __future__ import annotations

from types import SimpleNamespace

from app.modules.timesheet.application.bank_entries import _author_name


def test_author_name_with_employee():
    principal = SimpleNamespace(employee=SimpleNamespace(display_name="Иванов И. И."))
    assert _author_name(principal) == "Иванов И. И."
