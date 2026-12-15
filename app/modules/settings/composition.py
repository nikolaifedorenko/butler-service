"""Сборка параметров объекта."""
from sqlalchemy.orm import Session

from app.modules.timesheet.composition import batch_transaction, schedule_config

from .adapters.rules import rule_store as rule_store
from .application.rules import RulePorts


def rule_ports(db: Session) -> RulePorts:
    return RulePorts(rule_store(db), schedule_config(db), batch_transaction(db))
