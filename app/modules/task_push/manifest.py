"""Опциональные Web Push подписки сотрудников."""
from app.core.manifest import ModuleManifest

MODULE = ModuleManifest(
    name="task_push", title="Push-уведомления о задачах", order=91, layer=2,
    routers=("app.modules.task_push.interface.api:router",),
    models=("app.modules.task_push.adapters.orm",),
)
