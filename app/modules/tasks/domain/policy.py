"""Область видимости и допустимые изменения задачи."""
import datetime as dt
from dataclasses import dataclass, replace
from typing import Literal

from app.core.errors import Conflict, Forbidden, Validation

TaskStatus = Literal["todo", "in_progress", "done"]


@dataclass
class NewTask:
    title: str
    description: str
    due_at: dt.datetime
    assignee_id: int
    author_user_id: int
    author_employee_id: int | None
    author_name: str
    source_kind: str | None
    source_guest_id: int | None
    source_reservation_id: int | None
    source_event_date: dt.date | None


@dataclass
class TaskData(NewTask):
    id: int
    status: str
    revision: int


@dataclass(frozen=True)
class Mine:
    employee_id: int | None


@dataclass(frozen=True)
class Team:
    manage_all: bool
    author_id: int
    impersonated: bool
    employee_id: int | None
    targets: tuple[int, ...]


@dataclass
class TaskAccess:
    user_id: int
    employee_id: int | None
    impersonated: bool
    permissions: frozenset[str]
    targets: dict[int, str]

    @property
    def can_use_team(self) -> bool:
        return "tasks.assign" in self.permissions

    def authored(self, task: TaskData) -> bool:
        return task.author_user_id == self.user_id and (
            not self.impersonated or task.author_employee_id == self.employee_id)

    def manages(self, task: TaskData) -> bool:
        return self.can_use_team and (
            "tasks.manage_all" in self.permissions or self.authored(task) or task.assignee_id in self.targets)

    def can_assign(self, task: TaskData) -> bool:
        return bool(self.targets) and self.manages(task)

    def can_progress(self, task: TaskData) -> bool:
        return "tasks.manage_all" in self.permissions or (
            "tasks.view" in self.permissions and task.assignee_id == self.employee_id
        )

    def can_read(self, task: TaskData) -> bool:
        return self.can_progress(task) or self.manages(task)

    def mine(self) -> Mine:
        if "tasks.view" not in self.permissions:
            raise Forbidden("Нет доступа к своим задачам")
        return Mine(self.employee_id)

    def team(self) -> Team:
        if not self.can_use_team:
            raise Forbidden("Нет доступа к задачам команды")
        return Team("tasks.manage_all" in self.permissions, self.user_id,
                    self.impersonated, self.employee_id, tuple(self.targets))

    def require_target(self, assignee_id: int) -> None:
        if not self.can_use_team or assignee_id not in self.targets:
            raise Forbidden("Этому сотруднику нельзя назначить задачу")

    def change(self, task: TaskData, *, revision: int, assignee_id: int | None,
               status: TaskStatus | None) -> TaskData:
        """Оба права определяет исходная задача. Повтор не меняет ревизию."""
        if revision != task.revision:
            raise Conflict("Задача уже изменилась. Обновите карточку и повторите действие")
        if assignee_id is None and status is None:
            raise Validation("Укажите исполнителя или статус")
        if assignee_id is not None:
            self.require_target(assignee_id)
            if not self.manages(task):
                raise Forbidden("Этому сотруднику нельзя назначить задачу")
        if status is not None and not self.can_progress(task):
            raise Forbidden("Статус меняет исполнитель задачи")
        target = task.assignee_id if assignee_id is None else assignee_id
        state = task.status if status is None else status
        if (target, state) == (task.assignee_id, task.status):
            return task
        return replace(task, assignee_id=target, status=state, revision=task.revision + 1)
