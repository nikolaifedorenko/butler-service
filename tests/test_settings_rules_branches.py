"""Ветви настроек правил (settings/application/rules.py): отказы валидации базового
цикла (опорная дата, некорректный цикл блока) и неизвестного параметра,
добавление отсутствующей настройки."""
from __future__ import annotations

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Validation
from app.core.identity import User
from app.core.settings_store import Setting
from app.modules.settings.application import rules
from app.modules.settings.composition import rule_ports


def _admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def test_update_base_rejects_bad_anchor_and_bad_cycle(db):
    with pytest.raises(Validation, match="Опорная дата"):
        rules.update_base(rule_ports(db), _admin(db), rules.BaseIn(cycle="2/2", anchor="не-дата"))
    with pytest.raises(Validation, match="Блок «Смена 1»"):
        rules.update_base(rule_ports(db), _admin(db), rules.BaseIn(cycle="ноль", anchor="2024-01-01",
                                                      groups={"Смена 1": {}}))


def test_update_rules_rejects_unknown_key(db):
    with pytest.raises(Validation, match="Неизвестный параметр"):
        rules.update_rules(rule_ports(db), _admin(db), [rules.RuleIn(key="no_such_key", value="1")])


def test_update_rules_adds_missing_setting(db):
    """Настройки нет в таблице — создаётся новая строка; после теста — возврат как было."""
    key = next(iter(rules.DEFAULT_RULES))
    principal = _admin(db)
    old = db.get(Setting, key)
    old_value, old_description = (old.value, old.description) if old is not None else (None, "")
    db.execute(delete(Setting).where(Setting.key == key))
    db.commit()
    try:
        rules.update_rules(rule_ports(db), principal, [rules.RuleIn(key=key, value=str(rules.DEFAULT_RULES[key]))])
        fresh = db.get(Setting, key)
        assert fresh is not None and fresh.value == str(rules.DEFAULT_RULES[key])
    finally:
        db.execute(delete(Setting).where(Setting.key == key))
        if old is not None:
            db.add(Setting(key=key, value=old_value, description=old_description))
        db.commit()


def test_rule_audit_failure_restores_previous_value(app_stack, db, monkeypatch):
    key = "timeoff_default_hours"
    query = select(Setting.value).where(Setting.key == key)
    previous = db.scalar(query)
    value = "7" if previous != "7" else "8"
    deps = rule_ports(db)

    def reject_audit(principal, action, target, payload):
        deps.rules.flush()
        assert db.scalar(query) == value
        raise RuntimeError("Журнал недоступен")

    monkeypatch.setattr(deps.operation, "audit", reject_audit)
    with pytest.raises(RuntimeError, match="Журнал недоступен"):
        rules.update_rules(deps, _admin(db), [rules.RuleIn(key=key, value=value)])
    assert not db.in_transaction()
    with app_stack["SessionLocal"]() as other:
        assert other.scalar(query) == previous
