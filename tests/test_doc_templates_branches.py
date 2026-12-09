"""Ветви бланков документов (docs/application/doc_templates.py): ключа нет в таблице —
создаётся строка со значением по умолчанию."""
from __future__ import annotations

from sqlalchemy import select

from app.core.settings_store import Setting
from app.modules.docs.application import doc_templates

KEY = "tpl_time_off_request"


def test_save_doc_templates_creates_missing_row_with_default(db):
    # Чтение через Core: ORM-экземпляр в кэше сессии пережил бы Core-DELETE и
    # превратил бы последующие UPDATE/чтения в призрачные (StaleDataError/
    # ObjectDeletedError), если ключ создан соседним тестом этой же базы воркера.
    row0 = db.execute(select(Setting.value, Setting.description)
                      .where(Setting.key == KEY)).first()
    old_value, old_description = row0 if row0 else (None, None)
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
        if row0 is not None:
            db.add(Setting(key=KEY, value=old_value, description=old_description))
        db.commit()
