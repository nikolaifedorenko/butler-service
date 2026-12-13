"""Ветви поиска журнала аудита (audit/adapters/journal.py): текстовый поиск
и фильтр по автору добавляют условия выборки."""
from __future__ import annotations

from sqlalchemy.dialects import postgresql

from app.modules.audit.adapters import journal
from app.modules.audit.ports.journal import Filters


def test_query_with_text_and_actor_filters():
    sql = str(journal._query(Filters("гость", "", "иван", None, None)).compile(dialect=postgresql.dialect()))
    assert sql.lower().count("ilike") >= 2          # текстовый поиск (OR по полям) + автор


def test_audit_page_and_csv_share_filters(admin_client, db):
    """При одинаковом времени новые id вверху страницы. CSV не ограничен размером страницы."""
    import datetime as dt
    import uuid

    from sqlalchemy import delete

    from app.core.audit import AuditLog
    from app.core.time import local_midnight

    action = uuid.uuid4().hex
    day = "2037-10-22"

    ts = local_midnight(dt.date.fromisoformat(day))
    try:
        for target, actor in (("Первый", "Анна"), ("Второй", "Анна"), ("Другой", "Инна")):
            db.add(AuditLog(ts=ts, actor_name=actor, action=action, target=target, payload={"тег": "Сезон"}))
            db.flush()
        db.commit()
        params = {"q": "сезон", "actor": "анн", "action": action, "date_from": day, "date_to": day}
        for offset, wanted in ((0, "Второй"), (1, "Первый")):
            page = admin_client.get("/api/audit", params=params | {"limit": 1, "offset": offset}).json()
            assert page["total"] == 2
            assert [row["target"] for row in page["items"]] == [wanted]
            assert {"action": action, "title": action} in page["actions"]
        csv = admin_client.get("/api/audit/csv", params=params)
        assert csv.status_code == 200
        assert "Первый" in csv.text and "Второй" in csv.text and "Другой" not in csv.text
    finally:
        db.execute(delete(AuditLog).where(AuditLog.action == action))
        db.commit()
