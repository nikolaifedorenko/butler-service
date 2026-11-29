"""Общий тип нарушения конфигурации: (код проверки, минимальный контекст)."""
from __future__ import annotations

from collections.abc import Mapping

Violation = tuple[str, Mapping[str, object]]
