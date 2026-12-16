"""Формы и контракт API задач."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.schemas import ApiModel

from ..domain.policy import TaskStatus as TaskStatus

TaskScope = Literal["mine", "team"]
SourceKind = Literal["guest", "reservation", "event"]
EventKind = Literal["created", "assigned", "status", "comment"]


class TaskSourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: SourceKind
    guest_id: int | None = Field(None, ge=1)
    reservation_id: int | None = Field(None, ge=1)
    event_date: dt.date | None = None

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        actual = {key for key in ("guest_id", "reservation_id", "event_date") if getattr(self, key) is not None}
        expected = {
            "guest": {"guest_id"},
            "reservation": {"reservation_id"},
            "event": {"guest_id", "event_date"},
        }
        if actual != expected[self.kind]:
            raise ValueError("Укажите источник в соответствии с его видом")
        return self


class TaskCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    assignee_id: int = Field(ge=1)
    due_at: dt.datetime
    source: TaskSourceIn | None = None

    @field_validator("due_at", mode="before")
    @classmethod
    def has_time(cls, value: Any) -> Any:
        if isinstance(value, dt.datetime) or (isinstance(value, str) and re.match(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d", value)):
            return value
        raise ValueError("Укажите дату и время срока")


class TaskChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignee_id: int | None = Field(None, ge=1)
    status: TaskStatus | None = None
    revision: int = Field(ge=1)


class TaskCommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class TaskAssignmentRuleIn(BaseModel):
    from_role: str = Field(min_length=1, max_length=20)
    to_role: str = Field(min_length=1, max_length=20)


class TaskRulesIn(BaseModel):
    rules: list[TaskAssignmentRuleIn]


class TaskPersonOut(ApiModel):
    id: int
    name: str


class TaskSourceOut(ApiModel):
    kind: SourceKind
    guest_id: int | None
    reservation_id: int | None
    event_date: dt.date | None


class TaskSummaryOut(ApiModel):
    id: int
    title: str
    description: str
    due_at: str
    status: TaskStatus
    assignee: TaskPersonOut
    author: TaskPersonOut
    overdue: bool
    source: TaskSourceOut | None
    can_assign: bool
    can_progress: bool
    revision: int


class TaskEventOut(ApiModel):
    id: int
    kind: EventKind
    at: str
    actor_name: str
    text: str


class TaskDetailOut(TaskSummaryOut):
    history: list[TaskEventOut]


class TaskListOut(ApiModel):
    tasks: list[TaskSummaryOut]
    today: dt.date


class TaskRoleOut(ApiModel):
    code: str
    title: str


class TaskRuleOut(ApiModel):
    from_role: str
    to_role: str


class TaskRulesOut(ApiModel):
    roles: list[TaskRoleOut]
    rules: list[TaskRuleOut]
