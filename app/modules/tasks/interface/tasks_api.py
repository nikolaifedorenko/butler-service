"""HTTP API задач сотрудников."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import get_db
from app.core.permissions import require_perm
from app.core.schemas import ErrorOut, ValidationErrorOut

from ..application import tasks
from ..application.schemas import (
    TaskChangeIn,
    TaskCommentIn,
    TaskCreateIn,
    TaskDetailOut,
    TaskListOut,
    TaskPersonOut,
    TaskRulesIn,
    TaskRulesOut,
    TaskScope,
)

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
VIEW = require_perm("tasks.view", "tasks.assign")
ASSIGN = require_perm("tasks.assign")
RULES = require_perm("tasks.rules")


@router.get("", response_model=TaskListOut)
def list_tasks(scope: TaskScope = "mine", active_only: bool = False,
               principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.list_tasks(db, principal, scope, active_only=active_only)


@router.post("", response_model=TaskDetailOut)
def create_task(payload: TaskCreateIn, principal: Principal = Depends(ASSIGN), db: Session = Depends(get_db)):
    return tasks.create(db, principal, payload)


@router.get("/assignees", response_model=list[TaskPersonOut])
def assignees(principal: Principal = Depends(ASSIGN), db: Session = Depends(get_db)):
    return tasks.assignees(db, principal)


@router.get("/rules", response_model=TaskRulesOut)
def rules(principal: Principal = Depends(RULES), db: Session = Depends(get_db)):
    return tasks.rules(db)


@router.put("/rules", response_model=TaskRulesOut)
def replace_rules(payload: TaskRulesIn, principal: Principal = Depends(RULES), db: Session = Depends(get_db)):
    return tasks.replace_rules(db, principal, payload)


@router.get("/{task_id}", response_model=TaskDetailOut)
def task_detail(task_id: int, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.detail(db, principal, task_id)


@router.patch("/{task_id}", response_model=TaskDetailOut, responses={
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Изменение запрещено"},
    404: {"model": ErrorOut, "description": "Задача недоступна"},
    409: {"model": ErrorOut, "description": "Ревизия задачи уже изменилась"},
    422: {"model": ValidationErrorOut, "description": "Некорректные поля или данные задачи"},
})
def update_task(task_id: int, payload: TaskChangeIn, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.update(db, principal, task_id, payload)


@router.post("/{task_id}/comments", response_model=TaskDetailOut)
def add_comment(task_id: int, payload: TaskCommentIn, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.add_comment(db, principal, task_id, payload)
