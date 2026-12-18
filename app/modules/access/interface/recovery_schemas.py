from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.schemas import ApiModel

type Positive = Annotated[int, Field(gt=0, le=2147483647)]
type Channel = Literal["email", "telegram"]
type Code = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Target(Command):
    employee_id: Positive


class ContactRequest(Target):
    channel: Channel
    email: (
        Annotated[str, Field(pattern=r"^[a-zA-Z0-9_+.%-]+@[a-zA-Z0-9-]+(\.[a-zA-Z0-9-]+)+$", max_length=254)] | None
    ) = None

    @model_validator(mode="after")
    def validate_channel(self) -> Self:
        if (self.channel == "email") != (self.email is not None):
            raise ValueError("Почта требуется только при подтверждении почты")
        if self.email:
            self.email = self.email.lower()
        return self


class ContactRequestOut(ApiModel):
    version: int
    start: str | None


class ContactApproval(Target):
    channel: Channel
    version: Positive
    identity_checked: Literal[True]
    code: Code


class Invitation(Target):
    personal: bool
    identity_checked: bool = False

    @model_validator(mode="after")
    def checked(self) -> Self:
        if self.personal and not self.identity_checked:
            raise ValueError("Проверьте личность сотрудника")
        return self


class Issued(ApiModel):
    repeat: bool = False
    token: str | None
    code: str | None


class RecoveryRequest(Command):
    username: Annotated[str, Field(max_length=64)]


class RecoveryApproval(Target):
    personal: bool
    purpose: Literal["password", "device", "both"]
    identity_checked: Literal[True]
    code: Code
    second_identity_checked: bool = False
    decision: Literal["finish"] | None = None

    @model_validator(mode="after")
    def double_check(self) -> Self:
        if self.decision and (self.purpose != "both" or not self.second_identity_checked):
            raise ValueError("Повторно проверьте личность и введите второй код")
        return self


class Token(Command):
    token: Annotated[str, Field(min_length=1, max_length=128)]


class Complete(Token):
    password: Annotated[str, Field(max_length=1024)] | None = None


class Activate(Complete):
    code: Annotated[str, Field(pattern=r"^[0-9]{8}$")]


class NextStep(ApiModel):
    enrollment: bool


class Limits(Command):
    hours: Annotated[int, Field(gt=0, le=87600)]
    idle_minutes: Positive | None
    devices: Positive | None
    pair_attempts: Positive
    ip_attempts: Positive
    code_attempts: Positive


class Selection(Command):
    session_id: Positive


class SessionInfo(ApiModel):
    id: int
    created_at: datetime
    last_activity_at: datetime
    expires_at: datetime
    impersonated: bool
    current: bool


class ContactReview(ApiModel):
    value: str
    version: int
