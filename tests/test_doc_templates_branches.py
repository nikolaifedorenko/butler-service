"""Ветви бланков документов (docs/application/doc_templates.py): ключа нет в таблице —
создаётся строка со значением по умолчанию."""
from __future__ import annotations

from app.core.settings_store import Setting
from app.modules.docs.application import doc_templates

KEY = "tpl_time_off_request"


def test_save_doc_templates_creates_missing_row_with_default(db):
    old = db.get(Setting, KEY)
    old_value = old.value if old is not None else None
    db.execute(Setting.__table__.delete().where(Setting.key == KEY))
    db.flush()
    try:
        out = doc_templates.save_doc_templates(db, {})
        row = db.get(Setting, KEY)
        assert row is not None and row.value == doc_templates.KEYS[KEY]
        assert out[KEY.replace("tpl_", "")] == row.value
        again = doc_templates.save_doc_templates(db, {KEY.replace("tpl_", ""): "текст"})
        assert again[KEY.replace("tpl_", "")] == "текст"   # строка уже есть — обновление
    finally:
        db.rollback()          # сбросить состояние сессии до удаления/возврата строки
        db.execute(Setting.__table__.delete().where(Setting.key == KEY))
        if old is not None:
            db.add(Setting(key=KEY, value=old_value, description=old.description))
        db.commit()
