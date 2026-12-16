"""Оперативные задачи сотрудников, матрица назначений и неизменяемая история."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import CheckConstraint, Date, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.moment import Moment
from app.core.time import now


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("status IN ('todo', 'in_progress', 'done')", name="ck_tasks_status"),
        CheckConstraint("revision > 0", name="ck_tasks_revision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="todo")
    due_at: Mapped[dt.datetime] = mapped_column(Moment, index=True)
    assignee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    author_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    author_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    author_name: Mapped[str] = mapped_column(String(256))
    revision: Mapped[int] = mapped_column(default=1)
    source_kind: Mapped[str | None] = mapped_column(String(16))
    source_guest_id: Mapped[int | None] = mapped_column(ForeignKey("guests.id", ondelete="SET NULL"), index=True)
    source_reservation_id: Mapped[int | None] = mapped_column(ForeignKey("stays_reservations.id", ondelete="SET NULL"), index=True)
    source_event_date: Mapped[dt.date | None] = mapped_column(Date)


class TaskEvent(Base):
    __tablename__ = "task_events"
    __table_args__ = (
        CheckConstraint("kind IN ('created', 'assigned', 'status', 'comment')", name="ck_task_events_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    actor_name: Mapped[str] = mapped_column(String(280))
    at: Mapped[dt.datetime] = mapped_column(Moment, default=now)
    text: Mapped[str] = mapped_column(Text)


class AssignmentRule(Base):
    __tablename__ = "task_assignment_rules"

    from_role: Mapped[str] = mapped_column(ForeignKey("roles.code", ondelete="CASCADE"), primary_key=True)
    to_role: Mapped[str] = mapped_column(ForeignKey("roles.code", ondelete="CASCADE"), primary_key=True)
