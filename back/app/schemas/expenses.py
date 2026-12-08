"""Expense and budget schemas (F12). Amounts are integer cents."""

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

Kind = Literal["purchase", "reimbursement"]
Status = Literal["pending", "approved", "rejected", "paid", "canceled"]

# 1 000 000 € per request or budget line: far above an association's needs, far
# below the column's limit.
MAX_CENTS = 100_000_000


def _strip(v: str | None) -> str | None:
    return v.strip() if isinstance(v, str) else v


class ReceiptOut(BaseSchema):
    id: int
    filename: str
    content_type: str
    size: int
    created_at: datetime


class ExpenseOut(BaseSchema):
    id: int
    kind: Kind
    status: Status
    # None once the requester's account is deleted.
    requester: MemberCard | None
    # Who was reimbursed, kept for the accounts once a claim is paid.
    beneficiary_name: str | None
    category_id: int
    category_name: str
    title: str
    reason: str
    amount_cents: int
    spent_on: date | None
    event_id: int | None
    fiscal_year: int
    decided_by: MemberCard | None
    decided_at: datetime | None
    decision_note: str | None
    paid_at: date | None
    payment_reference: str | None
    created_at: datetime
    updated_at: datetime
    receipts: list[ReceiptOut]
    # The caller is the requester and it is still pending.
    can_edit: bool
    # The caller holds a finance role and isn't the requester.
    can_decide: bool


class ExpenseIn(BaseSchema):
    kind: Kind
    category_id: int
    title: str = Field(..., min_length=1, max_length=200)
    reason: str = Field(..., min_length=1, max_length=5000)
    amount_cents: int = Field(..., gt=0, le=MAX_CENTS)
    # When the money was (or will be) spent; it decides the fiscal year. Today when left out.
    spent_on: date | None = None
    event_id: int | None = None

    _strip = field_validator("title", "reason", mode="before")(_strip)


class ExpenseUpdate(BaseSchema):
    """Keys left out are unchanged; `null` clears `spent_on` or `event_id`."""

    kind: Kind | None = None
    category_id: int | None = None
    title: str | None = Field(None, min_length=1, max_length=200)
    reason: str | None = Field(None, min_length=1, max_length=5000)
    amount_cents: int | None = Field(None, gt=0, le=MAX_CENTS)
    spent_on: date | None = None
    event_id: int | None = None

    _strip = field_validator("title", "reason", mode="before")(_strip)

    @model_validator(mode="after")
    def _required_stay_set(self):
        for key in ("kind", "category_id", "title", "reason", "amount_cents"):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f"{key} can't be null")
        return self


class ApproveIn(BaseSchema):
    # Required when the amount goes over the category's remaining budget.
    decision_note: str | None = Field(None, max_length=2000)

    _strip = field_validator("decision_note", mode="before")(_strip)


class RejectIn(BaseSchema):
    decision_note: str = Field(..., min_length=1, max_length=2000)

    _strip = field_validator("decision_note", mode="before")(_strip)


class MarkPaidIn(BaseSchema):
    # The bank transfer's reference, or the supplier invoice number. Never an IBAN.
    payment_reference: str = Field(..., min_length=1, max_length=100)
    paid_at: date

    _strip = field_validator("payment_reference", mode="before")(_strip)

    @field_validator("paid_at")
    @classmethod
    def _not_in_future(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("paid_at can't be in the future")
        return v


class CategoryOut(BaseSchema):
    id: int
    name: str
    archived: bool


class CategoryIn(BaseSchema):
    name: str = Field(..., min_length=1, max_length=100)

    _strip = field_validator("name", mode="before")(_strip)


class CategoryUpdate(BaseSchema):
    name: str | None = Field(None, min_length=1, max_length=100)
    archived: bool | None = None

    _strip = field_validator("name", mode="before")(_strip)


class BudgetOut(BaseSchema):
    category_id: int
    fiscal_year: int
    allocated_cents: int


class BudgetIn(BaseSchema):
    allocated_cents: int = Field(..., ge=0, le=MAX_CENTS)


class SummaryLine(BaseSchema):
    allocated: int
    # Approved, not paid yet.
    committed: int
    spent: int
    # allocated − committed − spent; negative when over budget.
    remaining: int


class CategorySummary(SummaryLine):
    category_id: int
    category_name: str
    archived: bool


class BudgetSummary(BaseSchema):
    fiscal_year: int
    categories: list[CategorySummary]
    total: SummaryLine
    # Finance roles only (None otherwise): money received that year, net of
    # refunds, per payment kind (dues, ticket, donation, request, invoice)…
    income: dict[str, int] | None = None
    income_total: int | None = None
    # …and income_total − total.spent.
    balance: int | None = None
