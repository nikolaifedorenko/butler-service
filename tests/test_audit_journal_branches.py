"""Ветви поиска журнала аудита (audit/application/journal.py): текстовый поиск
и фильтр по автору добавляют условия выборки."""
from __future__ import annotations

from sqlalchemy.dialects import postgresql

from app.modules.audit.application import journal


def test_query_with_text_and_actor_filters():
    sql = str(journal._query("гость", "", "иван", None, None).compile(dialect=postgresql.dialect()))
    assert sql.lower().count("ilike") >= 2          # текстовый поиск (OR по полям) + автор
