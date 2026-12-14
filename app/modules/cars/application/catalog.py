"""Закрепление каров за сотрудниками в транзакции кадрового сценария."""
from __future__ import annotations

from ..ports.store import Car, CarAssignments


def assigned_car(store: CarAssignments, employee_id: int) -> Car | None:
    return next(iter(store.assigned_to(employee_id)), None)


def cars_by_employee(store: CarAssignments, employee_ids: list[int]) -> dict[int, Car]:
    """Пакетная выборка для списка сотрудников."""
    if not employee_ids:
        return {}
    return {car.assigned_to: car for car in store.assignments(employee_ids) if car.assigned_to is not None}


def release_assignments(store: CarAssignments, employee_id: int) -> None:
    """Снимаем все закрепления при увольнении, не меняя держателя кара."""
    for car in store.assigned_to(employee_id):
        car.assigned_to = None
        car.note = (car.note + "; " if car.note else "") + "закрепление снято: увольнение"
