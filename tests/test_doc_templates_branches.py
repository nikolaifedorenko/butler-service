"""Ветви бланков документов (docs/application/doc_templates.py): ключа нет в таблице —
создаётся строка со значением по умолчанию."""
from __future__ import annotations

from sqlalchemy import select

from app.core.settings_store import Setting
from app.modules.docs.adapters.statements import SqlStatementStore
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
        out = doc_templates.save_doc_templates(SqlStatementStore(db), {})
        row = db.get(Setting, KEY)
        assert row is not None and row.value == doc_templates.KEYS[KEY]
        assert out[KEY.replace("tpl_", "")] == row.value
        again = doc_templates.save_doc_templates(SqlStatementStore(db), {KEY.replace("tpl_", ""): "текст"})
        assert again[KEY.replace("tpl_", "")] == "текст"   # строка уже есть — обновление
    finally:
        db.rollback()          # сбросить состояние сессии до удаления/возврата строки
        db.execute(Setting.__table__.delete().where(Setting.key == KEY))
        if row0 is not None:
            db.add(Setting(key=KEY, value=old_value, description=old_description))
        db.commit()


def test_defaults_and_overrides_without_database():
    class MemorySettings:
        def __init__(self):
            self.values = {"doc_company": "", "doc_director": "Директору"}

        def template_values(self, keys):
            return {k: self.values[k] for k in keys if k in self.values}

        def write_template_values(self, values):
            self.values.update(values)

    settings = MemorySettings()
    current = doc_templates.load_doc_templates(settings)
    assert current["company"] == doc_templates.DEFAULT_COMPANY
    assert current["director"] == "Директору"
    saved = doc_templates.save_doc_templates(settings, {"director": None, "vacation": "Заявление"})
    assert saved["director"] == doc_templates.DEFAULT_DIRECTOR
    assert saved["vacation"] == "Заявление"
    assert set(settings.values) == set(doc_templates.KEYS)
