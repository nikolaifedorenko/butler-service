"""Общая для HTTP и воркера фабрика ресурсов сессии из bootstrap."""
from collections.abc import Callable

from sqlalchemy.orm import Session

from ..application.notifications import TaskResources

resources: Callable[[Session], TaskResources]
