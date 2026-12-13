"""Ветви экрана шахматки (board/application/board_screen.py): окно длиннее лимита —
отказ валидации."""
from __future__ import annotations

import datetime as dt

import pytest

from app.core.errors import Validation
from app.modules.board.application import board_screen
from app.modules.board.interface import readers


def test_butlers_board_rejects_too_long_window(db):
    first = dt.date(2029, 3, 1)
    with pytest.raises(Validation, match="не больше"):
        board_screen.butlers_board(readers.butlers(db), first, first + dt.timedelta(days=70))
