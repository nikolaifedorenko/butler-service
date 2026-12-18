from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.auth import Principal, current_principal
from app.core.config import settings
from app.core.db import get_db
from app.core.principal import SessionLimitReached
from app.core.schemas import Ok
from app.core.time import now

from ..application import contacts, invitations, recovery, sessions
from . import recovery_schemas as schema
from .auth_routes import _set_cookie, choose_session
from .schemas import ChooseSession


def private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(private)])
DB = Depends(get_db)
ACTOR = Depends(current_principal)


@router.post("/contacts/request", response_model=schema.ContactRequestOut)
def contact_request(body: schema.ContactRequest, db: Session = DB, p: Principal = ACTOR) -> schema.ContactRequestOut:
    return schema.ContactRequestOut(
        **contacts.request_contact(db, p, body.employee_id, body.channel, body.email, now())
    )


@router.post("/contacts/verify-email", response_model=Ok)
def verify_email(body: schema.Token, db: Session = DB) -> Ok:
    contacts.verify_email(db, body.token, now())
    return Ok()


@router.post("/contacts/approve", response_model=Ok)
def contact_approve(body: schema.ContactApproval, db: Session = DB, p: Principal = ACTOR) -> Ok:
    contacts.approve(db, p, body.employee_id, body.channel, body.version, body.code, now())
    return Ok()


@router.post("/invitations", response_model=schema.Issued)
def issue_invitation(body: schema.Invitation, db: Session = DB, p: Principal = ACTOR) -> schema.Issued:
    return schema.Issued(**invitations.invite(db, p, body.employee_id, body.personal, now()))


@router.post("/invitations/revoke", response_model=Ok)
def revoke_invitation(body: schema.Target, db: Session = DB, p: Principal = ACTOR) -> Ok:
    invitations.revoke(db, p, body.employee_id)
    return Ok()


@router.post("/invitations/send-code", response_model=Ok)
def send_code(body: schema.Token, db: Session = DB) -> Ok:
    invitations.send_code(db, body.token, now())
    return Ok()


def next_step(response: Response, challenge: str | None) -> schema.NextStep:
    if challenge:
        response.set_cookie(
            "factor_challenge", challenge, max_age=300, httponly=True, samesite="lax", secure=settings.cookie_secure
        )
    return schema.NextStep(enrollment=bool(challenge))


@router.post("/invitations/activate", response_model=schema.NextStep)
def activate(body: schema.Activate, response: Response, db: Session = DB) -> schema.NextStep:
    return next_step(response, invitations.activate(db, body.token, body.code, body.password, now()))


@router.post("/recovery/request", status_code=202, response_model=Ok)
def request_recovery(body: schema.RecoveryRequest, db: Session = DB) -> Ok:
    recovery.request(db, body.username)
    return Ok()


@router.post("/recovery/approve", response_model=schema.Issued)
def approve_recovery(body: schema.RecoveryApproval, db: Session = DB, p: Principal = ACTOR) -> schema.Issued:
    return schema.Issued(
        **recovery.approve(db, p, body.employee_id, body.purpose, body.personal, body.code, body.decision, now())
    )


@router.post("/recovery/complete", response_model=schema.NextStep)
def complete_recovery(body: schema.Complete, response: Response, db: Session = DB) -> schema.NextStep:
    return next_step(response, recovery.recover(db, body.token, body.password, now()))


@router.get("/limits", response_model=schema.Limits)
def get_limits(db: Session = DB, p: Principal = ACTOR) -> schema.Limits:
    return schema.Limits(**sessions.get_limits(db, p))


@router.put("/limits", response_model=schema.Limits)
def save_limits(body: schema.Limits, db: Session = DB, p: Principal = ACTOR) -> schema.Limits:
    return schema.Limits(**sessions.save_limits(db, p, body.model_dump(), now()))


@router.get("/sessions", response_model=list[schema.SessionInfo])
def list_sessions(db: Session = DB, p: Principal = ACTOR) -> list[schema.SessionInfo]:
    return [schema.SessionInfo(**row) for row in sessions.sessions(db, p, now())]


@router.delete("/sessions/{session_id}", response_model=Ok)
def revoke_session(session_id: int, db: Session = DB, p: Principal = ACTOR) -> Ok:
    sessions.modify(db, p, "revoke", now(), session_id)
    return Ok()


@router.post("/sessions/revoke-others", response_model=Ok)
def revoke_others(db: Session = DB, p: Principal = ACTOR) -> Ok:
    sessions.modify(db, p, "others", now())
    return Ok()


@router.post("/sessions/activity", response_model=Ok)
def activity(db: Session = DB, p: Principal = ACTOR) -> Ok:
    sessions.modify(db, p, "activity", now())
    return Ok()


@router.post("/sessions/replace", response_model=Ok | ChooseSession)
def replace_session(body: schema.Selection, request: Request, response: Response, db: Session = DB) -> Ok | ChooseSession:
    token = sessions.replace(db, request.cookies.get("session_choice", ""), body.session_id, now())
    if isinstance(token, SessionLimitReached):
        return choose_session(response, token)
    _set_cookie(response, token, db.info["session_seconds"])
    response.delete_cookie("session_choice")
    return Ok()


@router.get("/contacts/{employee_id}/{channel}", response_model=schema.ContactReview)
def review_contact(employee_id: int, channel: schema.Channel, db: Session = DB,
                   p: Principal = ACTOR) -> schema.ContactReview:
    return schema.ContactReview(**contacts.review(db, p, employee_id, channel))
