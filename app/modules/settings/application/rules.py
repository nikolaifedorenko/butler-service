"""Прочие правила объекта: правила расчёта, базовый цикл графика, реквизиты для документов.
Правила расчёта часов по версиям — в модуле ``timesheet`` (справочники движка)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.core.errors import Validation
from app.core.operation import OperationStore
from app.core.principal import Principal
from app.core.time import local_date
from app.modules.docs.application.doc_templates import load_doc_templates, save_doc_templates
from app.modules.docs.ports.statements import TemplateSettings
from app.modules.timesheet.application.base_schedule import (
    DEFAULT_BASE,
    load_base_config,
    save_base_config,
    working_flag,
)
from app.modules.timesheet.application.schedule_helpers import DEFAULT_RULES, load_rules, rule_options
from app.modules.timesheet.ports.grid import ScheduleConfig

from ..ports.rules import RuleStore


@dataclass(frozen=True)
class RulePorts:
    rules: RuleStore
    config: ScheduleConfig
    operation: OperationStore


class DocIn(BaseModel):
    """Реквизиты организации и тексты заявлений."""

    company: str = ""
    director: str = ""
    vacation: str = ""
    vacation_unpaid: str = ""
    day_off_hours: str = ""       # заявление на выходной за ранее отработанные часы
    time_off_request: str = ""    # заявление «отпросился с … до …»


class BaseIn(BaseModel):
    """Базовый цикл объекта: какие дни рабочие у каждого блока графика."""

    cycle: str = "2/2"
    anchor: str = "2024-01-01"
    groups: dict = {}


class RuleIn(BaseModel):
    key: str
    value: str


# Глобальные подстраховки модификаторов (уровень 7, CFG-MODIFIERS) и лимиты: читаются
# из действующей версии справочников, чтобы интерфейс показывал «Оплачиваются ли
# переработки» и соседние правила словами, а не только ключами в JSON.
DEFAULT_TITLES = {
    "pays_overtime": "Оплачиваются ли переработки",
    "double_overtime": "Двойные переработки",
    "plan_equals_fact": "План=Факт",
}
DEFAULT_HINTS = {
    "pays_overtime": "«Нет» — переработка дня уходит в банк часов по весу кода и не попадает в УТ",
    "double_overtime": "«Да» — вес часа переработки 2 (коды ДЯ2/ДН2). Дни производственного "
                       "календаря и ВИП-периоды подмешиваются автоматически",
    "plan_equals_fact": "«Авто» разрешается в «Да» только колонкой кода Табеля (стартово у «К»). "
                        "День без отметок и без факта считается отработанным как запланировано",
}


def defaults_of(deps: RulePorts, on: dt.date) -> dict:
    """Глобальные значения модификаторов и лимиты из версии, действующей на дату `on`."""
    ver = deps.rules.current(on)
    payload = ver.payload if ver else {}
    gd = payload.get("global_defaults") or {}
    return {
        "version": {"id": ver.id if ver else None,
                    "valid_from": ver.valid_from.isoformat() if ver else None,
                    "note": ver.note if ver else "", "on": on.isoformat()},
        "modifiers": [{"name": name, "title": DEFAULT_TITLES[name], "hint": DEFAULT_HINTS[name],
                       "value": gd.get(name)} for name in DEFAULT_TITLES],
        "limits": {"step_minutes": payload.get("step_minutes"),
                   "late_limit_minutes": payload.get("late_limit_minutes"),
                   "period_granularity": payload.get("period_granularity")},
    }


def view(deps: RulePorts, templates: TemplateSettings) -> dict:
    """Экран «Настройки»: правила, базовый цикл, реквизиты, счётчики данных и глобальные
    значения движка. Движок показан по версии, действующей сегодня; версии, которые вступят
    позже, перечислены отдельно — иначе завтрашние значения принимали бы за текущие."""
    rules = load_rules(deps.config)
    meta = {o["key"]: o for o in rule_options()}
    items = [{"key": k, "value": rules[k], "default": DEFAULT_RULES[k],
              "description": meta[k]["description"], "type": meta[k]["type"]} for k in DEFAULT_RULES]
    today = local_date()
    defaults = defaults_of(deps, today)
    defaults["upcoming_versions"] = [
        {"id": v.id, "valid_from": v.valid_from.isoformat(), "note": v.note or ""}
        for v in deps.rules.upcoming(today)]
    counts = deps.rules.counts()
    return {"rules": rules, "items": items, "counts": counts, "base": load_base_config(deps.config),
            "doc": load_doc_templates(templates), "engine_defaults": defaults}


def update_doc(deps: RulePorts, principal: Principal, data: DocIn, templates: TemplateSettings) -> dict:
    """Сохранить реквизиты организации и тексты заявлений для печати документов."""
    with deps.operation.transaction():
        doc = save_doc_templates(templates, data.model_dump())
        deps.operation.audit(principal, "doc_templates_update", "settings", {})
        return doc


def update_base(deps: RulePorts, principal: Principal, data: BaseIn) -> dict:
    """Сохранить базовый цикл объекта — он действует на все месяцы."""
    with deps.operation.transaction():
        try:
            dt.date.fromisoformat(data.anchor)
        except ValueError:
            raise Validation("Опорная дата должна быть в формате ГГГГ-ММ-ДД") from None
        cfg: dict[str, Any] = {"cycle": data.cycle, "anchor": data.anchor,
                               "groups": data.groups or DEFAULT_BASE["groups"]}
        probe = local_date()
        for name, group in cfg["groups"].items():
            try:
                working_flag(cfg, group, probe)
            except ValueError as exc:
                raise Validation(f"Блок «{name}»: {exc}") from exc
        save_base_config(deps.config, cfg)
        deps.operation.audit(principal, "base_cycle_update", "settings", cfg)
        deps.rules.flush()
        return load_base_config(deps.config)


def update_rules(deps: RulePorts, principal: Principal, items: list[RuleIn]) -> dict:
    """Сохранить правила; неизвестный параметр отклоняет всё сохранение."""
    with deps.operation.transaction():
        changed = {}
        store = deps.rules
        descriptions = {o["key"]: o["description"] for o in rule_options()}
        for item in items:
            if item.key not in DEFAULT_RULES:
                raise Validation(f"Неизвестный параметр: {item.key}")
            store.put(item.key, item.value, descriptions.get(item.key, ""))
            changed[item.key] = item.value
        deps.operation.audit(principal, "settings_update", "rules", changed)
        store.flush()
        return load_rules(deps.config)
