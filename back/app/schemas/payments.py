"""Payment schemas (F11). Amounts are integer cents, always in euros."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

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
    # What a donor wrote with a card donation, until its retention ends.
    message: str | None = None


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


class DonationIn(BaseSchema):
    """A public donation: no account, and never linked to one by the email."""

    amount_cents: int = Field(..., gt=0)
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    message: str | None = Field(None, max_length=1000)
    # A tax receipt (F10), when the association offers them
    # (`GET /public/donation/options`): the CERFA needs the donor's address.
    tax_receipt: bool = False
    address: str | None = Field(None, min_length=1, max_length=500)
    # Companies deduct under CGI art. 238 bis, individuals under art. 200.
    is_company: bool = False

    _strip = field_validator("name", "message", "address", mode="before")(_strip)

    @model_validator(mode="after")
    def _address_for_a_tax_receipt(self):
        if self.tax_receipt and not self.address:
            raise ValueError("A tax receipt needs the donor's postal address")
        if not self.tax_receipt:
            # Asked only for the receipt: never kept without it.
            self.address, self.is_company = None, False
        return self


class DonationOptionsOut(BaseModel):
    tax_receipts: bool
