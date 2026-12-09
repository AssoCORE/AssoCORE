"""Schemas for third-party invoices, billing contacts and tax receipts (F10, #316)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.payments import PAYMENT_MAX_CENTS
from app.schemas.classes import BaseSchema


def _strip(v):
    return v.strip() or None if isinstance(v, str) else v


class ContactIn(BaseSchema):
    name: str = Field(..., min_length=1, max_length=255)
    address: str = Field(..., min_length=1, max_length=500)
    email: EmailStr | None = None
    siret: str | None = Field(None, pattern=r"^\d{14}$")
    vat_number: str | None = Field(None, pattern=r"^[A-Z]{2}[A-Z0-9]{2,18}$")
    notes: str | None = Field(None, max_length=2000)

    _strip = field_validator("name", "address", "notes", mode="before")(_strip)


class ContactOut(BaseModel):
    id: int
    name: str
    address: str
    email: str | None
    siret: str | None
    vat_number: str | None
    notes: str | None
    created_at: datetime
    last_invoiced_at: datetime | None

    model_config = {"from_attributes": True}


class LineIn(BaseSchema):
    label: str = Field(..., min_length=1, max_length=255)
    quantity: int = Field(1, ge=1, le=100_000)
    unit_cents: int = Field(..., ge=0, le=100_000_000)

    _strip = field_validator("label", mode="before")(_strip)


class InvoiceIn(BaseSchema):
    """A draft: for a billing contact, whose details it copies, or for details
    typed in. Everything can change until it is issued."""

    contact_id: int | None = None
    recipient_name: str | None = Field(None, min_length=1, max_length=255)
    recipient_address: str | None = Field(None, min_length=1, max_length=500)
    recipient_email: EmailStr | None = None
    recipient_siret: str | None = Field(None, pattern=r"^\d{14}$")
    due_at: date | None = None
    lines: list[LineIn] = Field(default_factory=list, max_length=100)

    _strip = field_validator("recipient_name", "recipient_address", mode="before")(
        _strip
    )

    @model_validator(mode="after")
    def _a_recipient(self):
        if self.contact_id is None and not self.recipient_name:
            raise ValueError("Give contact_id or recipient_name")
        # Payable by its link, and within the column.
        if sum(ln.quantity * ln.unit_cents for ln in self.lines) > PAYMENT_MAX_CENTS:
            raise ValueError(f"An invoice's total is at most {PAYMENT_MAX_CENTS} cents")
        return self


class MarkPaidIn(BaseSchema):
    method: Literal["cash", "cheque", "transfer"] = "transfer"
    paid_at: date

    @field_validator("paid_at")
    @classmethod
    def _not_future(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("paid_at can't be in the future")
        return v


class PaymentLinkOut(BaseModel):
    request_id: int
    url: str


class TaxReceiptIn(BaseSchema):
    address: str = Field(..., min_length=1, max_length=500)
    is_company: bool = False

    _strip = field_validator("address", mode="before")(_strip)
