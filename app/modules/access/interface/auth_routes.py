"""Вход, выход, текущий пользователь, смена пароля, вход «как сотрудник».
Правила — в ``application/auth.py``; здесь — cookie сессии."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.auth import Principal, current_principal
from app.core.config import settings
from app.core.db import get_db
from app.core.errors import ServiceError
from app.core.net import client_ip
from app.core.permissions import require_perm
from app.core.principal import SessionLimitReached
from app.core.schemas import ErrorOut, Ok
from app.core.sessions import session_context

from ..application import auth, factors
from . import readers
from .schemas import (
    AuthContextOut,
    BackupOut,
    ChangePasswordIn,
    ChooseSession,
    ConfirmOut,
    FactorIn,
    FactorPasswordIn,
    FactorStatus,
    ImpersonateIn,
    LoginIn,
    LoginStep,
    MeOut,
    PasswordChangedOut,
    PasswordStep,
    SessionOut,
    SetupOut,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# код ошибки входа для формы: в адрес уходит он, а не текст и не пароль
FORM_ERROR_CODES = {429: "rate", 401: "auth", 403: "disabled"}


def _set_context_cookie(response: Response, context: str, seconds: int = settings.session_ttl_hours * 3600) -> None:
    # A readable notification for the UI. Authentication only consumes the HttpOnly session cookie.
    response.set_cookie("tt_auth_context", context, max_age=seconds,
                        httponly=False, samesite="lax", path="/", secure=settings.cookie_secure)


def _set_cookie(response: Response, token: str, seconds: int = settings.session_ttl_hours * 3600) -> None:
    response.set_cookie(settings.cookie_name, token, max_age=seconds,
                        httponly=True, samesite="lax", path="/", secure=settings.cookie_secure)
    _set_context_cookie(response, session_context(token), seconds)


@router.post(
    "/login",
    response_model=LoginStep,
    responses={
        401: {"model": ErrorOut, "description": "Неверный логин или пароль"},
        403: {"model": ErrorOut, "description": "Учётная запись отключена"},
        429: {"model": ErrorOut, "description": "Превышен лимит попыток входа"},
    },
)
def login(payload: LoginIn, response: Response, request: Request, db: Session = Depends(get_db)):
    step, token = auth.login(db, client_ip(request), payload.username, payload.password)
    set_factor_cookie(response, token)
    return {"next": step}


_FORM_REDIRECT = {
    "description": "Возврат в приложение",
    "headers": {
        "Location": {"schema": {"type": "string"}, "description": "Адрес перехода, при отказе с кодом ошибки"}
    },
}


@router.get("/login-form", response_class=RedirectResponse, status_code=303, responses={303: _FORM_REDIRECT})
def login_form_get():
    """Адрес формы входа принимает только POST. GET приходит от восстановленных вкладок —
    возвращаем в приложение, а не показываем «Not found»."""
    return RedirectResponse("/", status_code=303)


@router.post("/login-form", response_class=RedirectResponse, status_code=303, responses={303: _FORM_REDIRECT})
def login_form(request: Request, username: str = Form(""), password: str = Form(""), db: Session = Depends(get_db)):
    """Вход обычной формой с переадресацией: так менеджеры паролей браузера сразу предлагают
    сохранить пароль. Ошибка уходит кодом в адрес."""
    try:
        _principal, token = auth.login(db, client_ip(request), username, password, via_form=True)
    except ServiceError as exc:
        reason = "invite" if "приглашение" in exc.message else FORM_ERROR_CODES.get(exc.status_code, "auth")
        return RedirectResponse(f"/?login_error={reason}", status_code=303)
    response = RedirectResponse("/", status_code=303)
    set_factor_cookie(response, token)
    return response


@router.post("/logout", response_model=Ok)
def logout(response: Response, principal: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Выход: cookie удаляется, а все сессии пользователя отзываются на сервере."""
    auth.logout(db, principal)
    response.delete_cookie(settings.cookie_name, path="/")
    _set_context_cookie(response, "signed-out")
    return Ok()


@router.get("/me", response_model=MeOut)
def me(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Текущий пользователь, его права, меню и план на сегодня."""
    return auth.me(db, principal, readers.plan(db))


@router.get(
    "/context",
    response_model=AuthContextOut,
    responses={
        401: {"model": ErrorOut, "description": "Требуется вход"},
    },
)
def context(principal: Principal = Depends(current_principal)):
    """Отпечаток сессии текущего запроса."""
    return {"auth_context": principal.auth_context}


@router.post("/change-password", response_model=PasswordChangedOut)
def change_password(
    payload: ChangePasswordIn,
    response: Response,
    principal: Principal = Depends(current_principal),
    db: Session = Depends(get_db),
):
    """Сменить пароль, завершить все сеансы и потребовать новый вход с кодом."""
    auth.change_password(db, principal, payload.old_password, payload.new_password)
    response.delete_cookie(settings.cookie_name, path="/")
    _set_context_cookie(response, "signed-out")
    return PasswordChangedOut(auth_context="signed-out")


@router.post("/impersonate", response_model=SessionOut)
def impersonate(
    payload: ImpersonateIn,
    response: Response,
    principal: Principal = Depends(require_perm("employees.impersonate")),
    db: Session = Depends(get_db),
):
    """Смотреть интерфейс глазами сотрудника."""
    shown, token = auth.impersonate(db, principal, payload.employee_id)
    _set_cookie(response, token, db.info["session_seconds"])
    return {"user": shown.to_dict(), "auth_context": session_context(token)}


@router.post("/impersonate/stop", response_model=SessionOut)
def stop_impersonate(
    response: Response, principal: Principal = Depends(current_principal), db: Session = Depends(get_db)
):
    shown, token = auth.stop_impersonation(db, principal)
    _set_cookie(response, token, db.info["session_seconds"])
    return {"user": shown.to_dict(), "auth_context": session_context(token)}


def set_factor_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        "factor_challenge", token, max_age=300, httponly=True, samesite="lax", secure=settings.cookie_secure, path="/"
    )


def challenge(request: Request) -> str:
    return request.cookies.get("factor_challenge", "")


@router.get("/factor/status", response_model=FactorStatus)
def factor_status(request: Request, db: Session = Depends(get_db)):
    return {"next": factors.status(db, challenge(request))}


@router.post("/factor/activate", response_model=FactorStatus)
def factor_activate(payload: FactorIn, request: Request, response: Response, db: Session = Depends(get_db)):
    set_factor_cookie(response, factors.activate(db, challenge(request), payload.code))
    return {"next": "setup"}


@router.post("/factor/backup", response_model=FactorStatus)
def factor_backup(payload: FactorIn, request: Request, response: Response, db: Session = Depends(get_db)):
    set_factor_cookie(response, factors.backup(db, challenge(request), payload.code))
    return {"next": "setup"}


@router.post("/factor/backup/rotate", response_model=BackupOut)
def factor_rotate(
    payload: FactorIn, principal: Principal = Depends(current_principal), db: Session = Depends(get_db)
):
    return {"backup_codes": factors.rotate(db, principal, payload.code)}


@router.post("/factor/setup", response_model=SetupOut)
def factor_setup(request: Request, db: Session = Depends(get_db)):
    return factors.setup(db, challenge(request))


@router.post("/factor/confirm", response_model=ConfirmOut, response_model_exclude_none=True)
def factor_confirm(payload: FactorIn, request: Request, response: Response, db: Session = Depends(get_db)):
    codes = factors.confirm(db, challenge(request), payload.code)
    response.delete_cookie("factor_challenge")
    return {"next": "login", "backup_codes": codes}


def choose_session(response: Response, result: SessionLimitReached) -> ChooseSession:
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie("session_choice", result.token, max_age=result.remaining_seconds,
                        httponly=True, samesite="lax", secure=settings.cookie_secure)
    return ChooseSession.model_validate({"next": "choose_session", "sessions": result.sessions})


@router.post("/factor/verify", response_model=SessionOut | PasswordStep | ChooseSession)
def factor_verify(payload: FactorIn, request: Request, response: Response, db: Session = Depends(get_db)):
    result = factors.verify(db, challenge(request), payload.code)
    if isinstance(result, SessionLimitReached):
        response.delete_cookie("factor_challenge")
        return choose_session(response, result)
    principal, token = result
    if not principal:
        set_factor_cookie(response, token)
        return {"next": "change_password"}
    response.delete_cookie("factor_challenge")
    _set_cookie(response, token, db.info["session_seconds"])
    return {"user": principal.to_dict(), "auth_context": session_context(token)}


@router.post("/factor/password", response_model=ConfirmOut, response_model_exclude_none=True)
def factor_password(payload: FactorPasswordIn, request: Request, response: Response, db: Session = Depends(get_db)):
    factors.password(db, challenge(request), payload.new_password)
    response.delete_cookie("factor_challenge")
    return {"next": "login"}
