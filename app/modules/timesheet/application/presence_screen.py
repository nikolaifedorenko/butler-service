"""Вкладка «Отметки» — доска «прямо сейчас» (16.2): ответ экрана.

(a) сколько на работе, (b) сколько ожидается по Графику, (c) карточки открытых сессий
(«на работе с …», «забытый уход» виден как есть), (d) кто ещё должен прийти — ближайший
незавершённый ожидаемый подинтервал (v7.1/R40). Популяция — трудоустроенные на «сегодня»
(v7.1/R38). Тяжёлый конвейер не вызывается; ≤ 5 батч-запросов (16.1 п.4–5)."""
from __future__ import annotations

from app.core.errors import Conflict
from app.core.principal import Principal
from app.core.time import local_iso
from app.core.time import now as now_utc

from ..ports.screens import ScreenReader
from .months import settings_for_now
from .presence_board import presence_board
from .screen_values import no_employee
from .views import board_dict


def board(reader: ScreenReader, principal: Principal) -> dict:
    now = now_utc()
    ports = reader.engine(principal, now)
    try:
        # Settings месяца ЛОКАЛЬНОГО «сегодня» (16.2) — то же двухшаговое уточнение, что
        # внутри presence_board (общий помощник settings_for_now)
        st, today = settings_for_now(now, ports)
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    result = presence_board(now, ports)
    payload = board_dict(result, str(st.tz))
    ids = [int(i) for i in ({c["employee_id"] for c in payload["open_session_cards"]}
                            | {a["employee_id"] for a in payload["yet_to_come"]})]
    emps = reader.contacts(ids)
    missing = no_employee(phone=None, telegram=None)
    for card in payload["open_session_cards"]:
        card["employee"] = emps.get(card["employee_id"], missing)
    for item in payload["yet_to_come"]:
        item["employee"] = emps.get(item["employee_id"], missing)
    return {"now": local_iso(now, "minutes"),
            "today": today.isoformat(), **payload}
