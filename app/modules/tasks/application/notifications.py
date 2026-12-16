"""Постановка и доставка Web Push о назначении из одной транзакции с вызывающей операцией."""
from dataclasses import dataclass
from functools import partial

from app.modules.jobs.ports.queue import JobWriter
from app.modules.task_push.application.assignment import AssignmentPush, deliver_assignment
from app.modules.task_push.ports.store import PushStore

from ..ports.store import TaskStore
from .catalog import assignment_is_current


@dataclass(frozen=True)
class TaskResources:
    store: TaskStore
    push: PushStore
    jobs: JobWriter


def deliver_task_assignment(resources: TaskResources, payload: AssignmentPush) -> None:
    deliver_assignment(resources.push, payload, assignment_is_current=partial(assignment_is_current, resources.store))
