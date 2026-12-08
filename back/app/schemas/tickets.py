"""Paid event ticket schemas (F11, #302)."""

from datetime import datetime

from pydantic import Field

from app.core.payments import PAYMENT_MAX_CENTS, PAYMENT_MIN_CENTS
from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard
from app.schemas.payments import Method, Status


class PriceIn(BaseSchema):
    amount_cents: int = Field(..., ge=PAYMENT_MIN_CENTS, le=PAYMENT_MAX_CENTS)


class PriceOut(BaseSchema):
    event_id: int
    amount_cents: int


class TicketOut(BaseSchema):
    """One ticket payment: organisers and finance roles see who paid and how."""

    payment_id: int
    # None once the buyer's account is deleted (payer_name says who it was).
    member: MemberCard | None
    payer_name: str | None
    method: Method
    status: Status
    amount_cents: int
    refunded_cents: int
    paid_at: datetime | None
