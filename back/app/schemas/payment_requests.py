"""Payment request schemas (F11, #310)."""

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field, field_validator, model_validator

from app.core.payments import PAYMENT_MAX_CENTS, PAYMENT_MIN_CENTS
from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

Audience = Literal["members", "public"]


def _strip(v):
    return (v.strip() or None) if isinstance(v, str) else v


class RequestIn(BaseSchema):
    title: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    # None: the payer chooses, within the global bounds.
    amount_cents: int | None = Field(None, ge=PAYMENT_MIN_CENTS, le=PAYMENT_MAX_CENTS)
    audience: Audience
    # The members asked, for a `members` request.
    user_ids: list[int] = Field(default_factory=list, max_length=1000)
    expires_at: datetime | None = None
    max_payments: int | None = Field(None, ge=1)

    _strip = field_validator("title", "description", mode="before")(_strip)

    @model_validator(mode="after")
    def _audience(self):
        if self.audience == "members" and not self.user_ids:
            raise ValueError("A members request needs user_ids")
        if self.audience == "public" and self.user_ids:
            raise ValueError("A public request has no user_ids")
        return self


class RequestUpdate(BaseSchema):
    """Keys left out are unchanged. `active: false` closes it; `add_user_ids`
    asks more members (notified). The amount can't change once someone paid."""

    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    amount_cents: int | None = Field(None, ge=PAYMENT_MIN_CENTS, le=PAYMENT_MAX_CENTS)
    expires_at: datetime | None = None
    max_payments: int | None = Field(None, ge=1)
    active: bool | None = None
    add_user_ids: list[int] = Field(default_factory=list, max_length=1000)

    _strip = field_validator("title", "description", mode="before")(_strip)

    @model_validator(mode="after")
    def _required_stay_set(self):
        for key in ("title", "active"):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f"{key} can't be null")
        return self


class TargetOut(BaseSchema):
    member: MemberCard
    paid: bool


class RequestOut(BaseSchema):
    id: int
    title: str
    description: str | None
    amount_cents: int | None
    audience: Audience
    active: bool
    open: bool
    expires_at: datetime | None
    max_payments: int | None
    created_at: datetime
    # The caller's own status, for a member it is addressed to.
    paid: bool | None = None
    # Finance roles only (None otherwise).
    public_url: str | None = None
    targets: list[TargetOut] | None = None
    payments_count: int | None = None
    collected_cents: int | None = None


class RequestCheckoutIn(BaseSchema):
    # Only for a free-amount request.
    amount_cents: int | None = Field(None, ge=PAYMENT_MIN_CENTS, le=PAYMENT_MAX_CENTS)


class PublicRequestOut(BaseSchema):
    title: str
    description: str | None
    amount_cents: int | None
    open: bool


class PublicCheckoutIn(BaseSchema):
    amount_cents: int | None = Field(None, ge=PAYMENT_MIN_CENTS, le=PAYMENT_MAX_CENTS)
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr

    _strip = field_validator("name", mode="before")(_strip)
