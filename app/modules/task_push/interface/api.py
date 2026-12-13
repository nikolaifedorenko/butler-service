"""Собственная подписка браузера на Web Push."""
from collections.abc import Callable

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import Principal, current_principal
from app.core.db import get_db
from app.core.schemas import ApiModel

from ..application import subscriptions
from ..application.config import push_config
from ..ports.store import PushStore

_push_store: Callable[[Session], PushStore]


def set_push_store(factory: Callable[[Session], PushStore]) -> None:
    global _push_store
    _push_store = factory


router = APIRouter(prefix="/api/task-push", tags=["task-push"])


class PushConfigOut(ApiModel):
    enabled: bool
    public_key: str | None


class EndpointIn(BaseModel):
    endpoint: str = Field(max_length=2048)


class SubscriptionKeysIn(BaseModel):
    p256dh: str = Field(max_length=87)
    auth: str = Field(max_length=22)


class SubscriptionIn(EndpointIn):
    keys: SubscriptionKeysIn


@router.get("/config", response_model=PushConfigOut)
def config(response: Response, principal: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> PushConfigOut:
    response.headers["Cache-Control"] = "no-store"
    vapid = push_config()
    if (vapid is not None and subscriptions.eligible(principal)
            and subscriptions.has_task_access(_push_store(db), principal.user.id, principal.user.role)):
        return PushConfigOut(enabled=True, public_key=vapid.public_key)
    return PushConfigOut(enabled=False, public_key=None)


@router.put("/subscription", status_code=204, response_class=Response)
def subscribe(payload: SubscriptionIn, principal: Principal = Depends(current_principal),
              db: Session = Depends(get_db)) -> Response:
    subscriptions.subscribe(_push_store(db), principal, payload.endpoint, payload.keys.p256dh, payload.keys.auth)
    return Response(status_code=204)


@router.delete("/subscription", status_code=204, response_class=Response)
def unsubscribe(payload: EndpointIn, principal: Principal = Depends(current_principal),
                db: Session = Depends(get_db)) -> Response:
    subscriptions.unsubscribe(_push_store(db), principal, payload.endpoint)
    return Response(status_code=204)
