"""Вход и сессия: проверка учётных данных, лимит попыток, выход, смена пароля, вход «как
сотрудник».

Сессия — случайный токен в cookie и запись в таблице user_sessions (core/sessions.py): операции
возвращают токен, cookie ставит роутер. Выход и смена пароля удаляют все сессии пользователя
на всех устройствах.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from app.core import manifest
from app.core.errors import Forbidden, NotFound, Rejected, TooManyRequests, Unauthorized, Validation
from app.core.operation import Commit, atomic
from app.core.principal import Principal
from app.core.time import local_iso, local_now, now, to_local
from app.modules.timesheet.application.punch_plan import plan_for_date
from app.modules.timesheet.ports.calculations import PlanReader

from ..ports.auth import AuthServices, AuthStore
from . import factors
from .passwords import store as password_store

_services: AuthServices
_factory: Callable[[Commit], AuthStore]


def set_auth_store(factory: Callable[[Commit], AuthStore], services: AuthServices) -> None:
    global _factory, _services
    _services = services
    _factory = factory


def _store(db: Commit) -> AuthStore:
    return _factory(db)


# лимит входа: неудачи за окно — на пару «адрес + логин» и на адрес целиком (перебор логинов).
# Счётчик — таблица login_attempts: он общий для всех процессов сервера.
LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_ATTEMPTS = 10
LOGIN_MAX_PER_IP = 50


# ─────────────────────────── лимит попыток ───────────────────────────

def _window_start() -> dt.datetime:
    return now() - dt.timedelta(seconds=LOGIN_WINDOW_SECONDS)


def attempt_key(ip: str, username: str) -> str:
    """Ключ счётчика — пара «адрес + логин»: чужие неудачи с того же адреса вход не блокируют,
    а свой успешный вход не сбрасывает счётчик перебора чужого пароля."""
    return f"ip:{ip}|user:{username.strip().lower()[:26]}"


def _too_many_attempts(db: Commit, ip: str, username: str) -> bool:
    store = _store(db)
    store.lock_login_attempts(ip)
    since = _window_start()
    pair, address = store.attempt_limits()
    if store.attempts(since, attempt_key(ip, username)) >= pair:
        return True
    return store.ip_attempts(since, ip) >= address


def _record_failure(db: Commit, ip: str, username: str) -> None:
    """Записать неудачную попытку — своей фиксацией: вход отказом откатил бы и её.
    Заодно удаляются записи старше окна, таблица не растёт."""
    _store(db).record_failure(_window_start(), attempt_key(ip, username))
    db.commit()


# ─────────────────────────── вход и выход ───────────────────────────

def _authenticate(db: Commit, ip: str, username: str, password: str) -> Principal:
    if _too_many_attempts(db, ip, username):
        raise TooManyRequests("Слишком много неудачных попыток входа. Подождите несколько минут.")
    store = _store(db)
    try:
        _services.passwords.validate_login(password)
    except Validation as exc:
        _record_failure(db, ip, username)
        raise Unauthorized(f"Неверный логин или пароль. {exc}") from None
    candidate = store.candidate(username.strip().lower())
    # хеш считается и для несуществующего логина: по времени ответа логин не угадать
    stored = candidate.user.password_hash if candidate and candidate.user.password_hash else _services.dummy_hash
    if not _services.verify(password, stored) or not candidate or not candidate.user.password_hash:
        _record_failure(db, ip, username)
        raise Unauthorized("Неверный логин или пароль")
    user = candidate.user
    if not user.is_active:
        raise Forbidden("Учётная запись отключена")
    store.clear_failures(attempt_key(ip, username))
    if _services.needs_rehash(stored):
        user.password_hash = _services.passwords.hash(password)     # хеш со старыми параметрами обновляется при входе
    candidate.employee = store.employee(user.employee_id) if user.employee_id else None
    return candidate


@atomic(_store)
def login(db: Commit, ip: str, username: str, password: str, *, via_form: bool = False) -> tuple[str, str]:
    principal = _authenticate(db, ip, username, password)
    return factors.password_ok(db, principal, factors.clock())


def _verified(principal: Principal) -> dt.datetime:
    if principal.factor_verified_at is None:
        raise Unauthorized("Требуется второй фактор")
    return principal.factor_verified_at


@atomic(_store)
def logout(db: Commit, principal: Principal) -> None:
    """Выход: все сессии пользователя удаляются — украденная cookie перестаёт работать."""
    user = principal.user
    _store(db).revoke_all(user.id)
    _store(db).audit(principal, "logout", f"user:{user.username}")


@atomic(_store)
def change_password(db: Commit, principal: Principal, old_password: str, new_password: str) -> None:
    """Сменить пароль и завершить все сеансы, включая текущий."""
    user = principal.user
    if principal.impersonated:
        raise Forbidden("Выйдите из режима сотрудника")
    repo = password_store(db)
    repo.policy(lock=True)
    stored, _ = repo.current(user.id, lock=True)
    if not _store(db).consume_session(principal):
        raise Unauthorized("Сеанс завершён")
    try:
        _services.passwords.validate_login(old_password)
    except Validation as exc:
        raise Rejected(f"Неверный текущий пароль. {exc}") from None
    if not stored or not _services.verify(old_password, stored):
        raise Rejected("Неверный текущий пароль")
    try:
        _services.passwords.install(db, user.id, new_password, now())
    except Validation as exc:
        raise Rejected(str(exc)) from None
    _store(db).revoke_all(user.id)
    from .contacts import invalidate

    invalidate(db, user.id)
    _store(db).audit(principal, "password_change", f"user:{user.username}")


# ─────────────────────────── вход «как сотрудник» ───────────────────────────

@atomic(_store)
def impersonate(db: Commit, principal: Principal, employee_id: int) -> tuple[Principal, str]:
    """Смотреть интерфейс глазами сотрудника, без его пароля. Войти можно только «как» того,
    чьей учётной записью действующий управляет по иерархии ролей."""
    if not _services.allow_impersonation():
        raise Forbidden("Вход от имени сотрудника отключён")
    employee = _store(db).employee(employee_id)
    if not employee or not employee.active:
        raise NotFound("Сотрудник не найден")
    expires_at = _store(db).consume_session(principal)
    if expires_at is None:
        raise Unauthorized("Сеанс завершён")
    _store(db).check_target(principal, employee.id)
    _store(db).audit(principal, "impersonate", f"employee:{employee.id}", {"employee": employee.full_name})
    target = Principal(principal.user, employee, True)
    return target, _store(db).issue(target, verified_at=_verified(principal), expires_at=expires_at)


@atomic(_store)
def stop_impersonation(db: Commit, principal: Principal) -> tuple[Principal, str]:
    if not principal.impersonated:
        raise Rejected("Вы не в режиме просмотра от имени сотрудника")
    expires_at = _store(db).consume_session(principal)
    if expires_at is None:
        raise Unauthorized("Сеанс завершён")
    employee = _store(db).employee(principal.user.employee_id) if principal.user.employee_id else None
    _store(db).audit(principal, "impersonate_stop", "")
    target = Principal(principal.user, employee)
    return target, _store(db).issue(target, verified_at=_verified(principal), expires_at=expires_at)


# ─────────────────────────── текущий пользователь ───────────────────────────

def me(db: Commit, principal: Principal, plan: PlanReader) -> dict:
    """Текущий пользователь: права, роли, меню и экраны по правам, план на сегодня."""
    clock = local_now()
    perms = set(_store(db).permissions(principal))
    data = {"user": principal.to_dict(), "auth_context": principal.auth_context,
            "server_time_local": local_iso(clock),
            "today": None, "permissions": sorted(perms),
            "roles": [{"code": code, "title": title} for code, title in _store(db).roles()],
            "assignable_roles": _store(db).assignable(principal),
            **manifest.ui_for(perms, has_employee=principal.employee is not None)}
    if principal.employee:
        today = clock.date()
        shift, planned_start, planned_end, _plan_date, parts = plan_for_date(plan, principal.employee.id, today)
        data["today"] = {
            "date": today.isoformat(),
            "shift": shift,              # отрезок Графика либо None
            "planned_start": local_iso(planned_start, "minutes"),
            "planned_end": local_iso(planned_end, "minutes"),
            "expected": [[to_local(a).strftime("%H:%M"), to_local(b).strftime("%H:%M")] for a, b in parts],
        }
    return data
