"""API экрана «Настройки»: прочие правила объекта. Правила — в ``application/rules.py``;
правила расчёта часов по версиям — /api/engine-settings."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.modules.docs.ports.statements import TemplateSettings
from app.modules.settings.composition import rule_ports

from ..application import rules
from ..application.rules import BaseIn, DocIn, RuleIn
from .schemas import BaseSavedOut, DocSavedOut, RulesSavedOut, SettingsOut

_template_settings: Callable[[Session], TemplateSettings]


def set_template_settings(factory: Callable[[Session], TemplateSettings]) -> None:
    global _template_settings
    _template_settings = factory


router = APIRouter(prefix="/api/settings", tags=["settings"])
EDIT = require_perm("settings.edit")


@router.get("", response_model=SettingsOut)
def get_settings_api(principal: Principal = Depends(require_perm("settings.view")), db: Session = Depends(get_db)):
    return rules.view(rule_ports(db), _template_settings(db))


@router.put("/doc", response_model=DocSavedOut)
def update_doc(payload: DocIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Реквизиты организации и тексты заявлений для печати документов."""
    return {"doc": rules.update_doc(rule_ports(db), principal, payload, _template_settings(db))}


@router.put("/base", response_model=BaseSavedOut)
def update_base(payload: BaseIn, principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Базовый цикл объекта: какие дни рабочие у каждого блока графика."""
    return {"base": rules.update_base(rule_ports(db), principal, payload)}


@router.put("", response_model=RulesSavedOut)
def update_settings(payload: list[RuleIn], principal: Principal = Depends(EDIT), db: Session = Depends(get_db)):
    """Сохранить правила объекта."""
    return {"rules": rules.update_rules(rule_ports(db), principal, payload)}
