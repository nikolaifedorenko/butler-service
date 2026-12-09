"""Ветви видов заявлений (timesheet/application/statement_kinds.py): без подключённого
поиска — RuntimeError с подсказкой."""
from __future__ import annotations

import pytest

from app.modules.timesheet.application import statement_kinds


def test_statement_kind_lookup_without_wire_is_error(monkeypatch):
    monkeypatch.setattr(statement_kinds, "_lookup", None)
    with pytest.raises(RuntimeError, match="bootstrap.registry.wire"):
        statement_kinds.statement_kind_exists(None, "X")
