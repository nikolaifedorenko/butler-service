"""Оперативные задачи сотрудников."""
from __future__ import annotations

from app.core.manifest import EVERYONE, SUPERVISOR_UP, JobSpec, MenuItem, ModuleManifest, Perm

MODULE = ModuleManifest(
    name="tasks", title="Задачи", order=78, layer=5,
    routers=("app.modules.tasks.interface.tasks_api:router",),
    models=("app.modules.tasks.adapters.orm",),
    jobs=(JobSpec("task_assignment_push", "app.modules.tasks.application.notifications:deliver_task_assignment"),),
    permissions=(
        Perm("tasks.view", "Задачи", "Смотреть свои задачи и менять их статус", EVERYONE),
        Perm("tasks.assign", "Задачи", "Назначать задачи по настроенным правилам", SUPERVISOR_UP),
        Perm("tasks.manage_all", "Задачи", "Управлять всеми задачами", admin_only=True),
        Perm("tasks.rules", "Задачи", "Настраивать правила назначения задач", admin_only=True),
    ),
    audit_actions={"tasks_rules": "Правила назначения задач"},
    menu=(MenuItem("tasks", "Задачи", 59, ("tasks.assign",)),),
)
