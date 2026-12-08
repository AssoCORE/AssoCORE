"""Payment schemas (F11). Amounts are integer cents, always in euros."""

from datetime import date, datetime
from typing import Literal

from pydantic import EmailStr, Field, field_validator

from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

Kind = Literal["dues", "ticket", "donation", "request", "invoice"]
Method = Literal["stripe", "cash", "cheque", "transfer"]
Status = Literal[
    "pending", "succeeded", "failed", "canceled", "refunded", "partially_refunded"
]


def _strip(v):
    return v.strip() or None if isinstance(v, str) else v


class PaymentOut(BaseSchema):
    id: int
    kind: Kind
    method: Method
    status: Status
    amount_cents: int
    refunded_cents: int
    description: str
    # The member who paid; None for public payers and once the account is deleted.
    user: MemberCard | None
    # Who paid without an account, or who did once their account was deleted.
    payer_name: str | None
    payer_email: str | None
    plan_id: int | None
    event_id: int | None
    request_id: int | None
    note: str | None
    created_at: datetime
    paid_at: datetime | None
    fiscal_year: int | None
    recorded_by: MemberCard | None


class ManualPaymentIn(BaseSchema):
    """Money received off-platform, recorded by the treasurer. The target fields
    a kind needs: `user_id` (or `payer_name` for someone without an account),
    `plan_id` for dues, `event_id` for a ticket, `request_id` for a request."""

    kind: Kind
    method: Literal["cash", "cheque", "transfer"]
    # Required when what is paid for has no fixed price (donations, free-amount requests).
    amount_cents: int | None = Field(None, gt=0)
    paid_at: date
    note: str | None = Field(None, max_length=2000)
    user_id: int | None = None
    payer_name: str | None = Field(None, max_length=255)
    payer_email: EmailStr | None = None
    plan_id: int | None = None
    event_id: int | None = None
    request_id: int | None = None

    _strip = field_validator("note", "payer_name", mode="before")(_strip)

    @field_validator("paid_at")
    @classmethod
    def _not_in_future(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("paid_at can't be in the future")
        return v


class RefundIn(BaseSchema):
    # All of what is left when omitted.
    amount_cents: int | None = Field(None, gt=0)
