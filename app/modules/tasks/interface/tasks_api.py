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
from . import providers

router = APIRouter(prefix="/api/tasks", tags=["tasks"], responses={
    401: {"model": ErrorOut, "description": "Требуется вход"},
    403: {"model": ErrorOut, "description": "Нет доступа к операции с задачами"},
})
_TASK_MISSING = {"model": ErrorOut, "description": "Задача недоступна"}
_TASK_INVALID = {"model": ValidationErrorOut, "description": "Некорректные поля или данные задачи"}

VIEW = require_perm("tasks.view", "tasks.assign")
ASSIGN = require_perm("tasks.assign")
RULES = require_perm("tasks.rules")


@router.get("", response_model=TaskListOut)
def list_tasks(scope: TaskScope = "mine", active_only: bool = False,
               principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.list_tasks(providers.resources(db).store, principal, scope, active_only=active_only)


@router.post("", response_model=TaskDetailOut, responses={
    404: {"model": ErrorOut, "description": "Гость или бронь не найдены"},
    422: _TASK_INVALID,
})
def create_task(payload: TaskCreateIn, principal: Principal = Depends(ASSIGN), db: Session = Depends(get_db)):
    return tasks.create(providers.resources(db), principal, payload)


@router.get("/assignees", response_model=list[TaskPersonOut])
def assignees(principal: Principal = Depends(ASSIGN), db: Session = Depends(get_db)):
    return tasks.assignees(providers.resources(db).store, principal)


@router.get("/rules", response_model=TaskRulesOut)
def rules(principal: Principal = Depends(RULES), db: Session = Depends(get_db)):
    return tasks.rules(providers.resources(db).store)


@router.put("/rules", response_model=TaskRulesOut, responses={
    422: {"model": ValidationErrorOut, "description": "Некорректные поля или роли в правилах назначения"},
})
def replace_rules(payload: TaskRulesIn, principal: Principal = Depends(RULES), db: Session = Depends(get_db)):
    return tasks.replace_rules(providers.resources(db).store, principal, payload)


@router.get("/{task_id}", response_model=TaskDetailOut, responses={404: _TASK_MISSING})
def task_detail(task_id: int, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.detail(providers.resources(db).store, principal, task_id)


@router.patch("/{task_id}", response_model=TaskDetailOut, responses={
    403: {"model": ErrorOut, "description": "Изменение запрещено"},
    404: _TASK_MISSING,
    409: {"model": ErrorOut, "description": "Ревизия задачи уже изменилась"},
    422: _TASK_INVALID,
})
def update_task(task_id: int, payload: TaskChangeIn, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.update(providers.resources(db), principal, task_id, payload)


@router.post("/{task_id}/comments", response_model=TaskDetailOut, responses={
    404: _TASK_MISSING,
    422: {"model": ValidationErrorOut, "description": "Некорректные поля или пустой комментарий"},
})
def add_comment(task_id: int, payload: TaskCommentIn, principal: Principal = Depends(VIEW), db: Session = Depends(get_db)):
    return tasks.add_comment(providers.resources(db).store, principal, task_id, payload)
