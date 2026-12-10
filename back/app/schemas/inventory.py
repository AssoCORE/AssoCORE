"""Inventory and loan schemas (F13)."""

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

Kind = Literal["consumable", "equipment"]
# What a manager records by hand.
Reason = Literal["purchase", "use", "loss", "adjustment"]
# Plus a move between places (POST /inventory/{id}/move), which comes in pairs.
AnyReason = Literal["purchase", "use", "loss", "adjustment", "move"]
LoanStatus = Literal[
    "requested", "approved", "rejected", "canceled", "out", "returned", "lost"
]
MAX_QUANTITY = 1_000_000


def _strip(v):
    return (v.strip() or None) if isinstance(v, str) else v


class MovementOut(BaseSchema):
    id: int
    delta: int
    reason: AnyReason
    note: str | None
    event_id: int | None
    expense_id: int | None
    created_at: datetime
    # None once the account is deleted or after the retention period.
    user: MemberCard | None


class ItemOut(BaseSchema):
    id: int
    name: str
    description: str | None
    kind: Kind
    location: str | None
    unit: str
    # What the association owns.
    quantity: int
    # What can be lent or used now: quantity − reserved − out on loan.
    available: int
    low_stock_threshold: int | None
    low_stock: bool
    loanable: bool
    responsible: MemberCard | None
    has_photo: bool
    archived: bool
    created_at: datetime
    updated_at: datetime
    # Managers only (None otherwise): the latest movements, newest first.
    movements: list[MovementOut] | None = None


class ItemIn(BaseSchema):
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    kind: Kind
    location: str | None = Field(None, max_length=200)
    unit: str = Field("unité", min_length=1, max_length=50)
    # The stock it starts with, recorded as an adjustment movement.
    quantity: int = Field(0, ge=0, le=MAX_QUANTITY)
    low_stock_threshold: int | None = Field(None, ge=0, le=MAX_QUANTITY)
    # Equipment is loanable unless said otherwise; consumables never are.
    loanable: bool | None = None
    responsible_id: int | None = None

    _strip = field_validator("name", "description", "location", "unit", mode="before")(
        _strip
    )


class ItemUpdate(BaseSchema):
    """Keys left out are unchanged; `null` clears the optional ones. The
    quantity changes only through a movement."""

    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    kind: Kind | None = None
    location: str | None = Field(None, max_length=200)
    unit: str | None = Field(None, min_length=1, max_length=50)
    low_stock_threshold: int | None = Field(None, ge=0, le=MAX_QUANTITY)
    loanable: bool | None = None
    responsible_id: int | None = None
    archived: bool | None = None

    _strip = field_validator("name", "description", "location", "unit", mode="before")(
        _strip
    )

    @model_validator(mode="after")
    def _required_stay_set(self):
        for key in ("name", "kind", "unit", "loanable", "archived"):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f"{key} can't be null")
        return self


class MovementIn(BaseSchema):
    delta: int = Field(..., ge=-MAX_QUANTITY, le=MAX_QUANTITY)
    reason: Reason
    note: str | None = Field(None, max_length=2000)
    event_id: int | None = None
    # The paid expense (F12) that bought it, for a purchase.
    expense_id: int | None = None

    _strip = field_validator("note", mode="before")(_strip)


class MoveIn(BaseSchema):
    quantity: int = Field(..., gt=0, le=MAX_QUANTITY)
    location: str = Field(..., min_length=1, max_length=200)

    _strip = field_validator("location", mode="before")(_strip)


class LoanOut(BaseSchema):
    id: int
    item_id: int
    item_name: str
    quantity: int
    status: LoanStatus
    from_date: date
    due_at: date
    event_id: int | None
    requested_at: datetime
    decided_at: datetime | None
    decision_note: str | None
    handed_out_at: datetime | None
    returned_at: datetime | None
    returned_quantity: int | None
    condition_note: str | None
    overdue: bool
    # Who borrowed: the borrower and managers only.
    borrower: MemberCard | None
    borrower_name: str | None
    is_mine: bool


class LoanIn(BaseSchema):
    quantity: int = Field(1, ge=1, le=MAX_QUANTITY)
    from_date: date
    due_at: date
    event_id: int | None = None
    # Managers only: lend it now, to a member (`borrower_id`) or someone without
    # an account (`borrower_name`), without a request.
    hand_out_now: bool = False
    borrower_id: int | None = None
    borrower_name: str | None = Field(None, max_length=255)

    _strip = field_validator("borrower_name", mode="before")(_strip)

    @model_validator(mode="after")
    def _dates(self):
        if self.due_at < self.from_date:
            raise ValueError("due_at is before from_date")
        return self


class DecisionIn(BaseSchema):
    decision_note: str | None = Field(None, max_length=2000)

    _strip = field_validator("decision_note", mode="before")(_strip)


class ReturnIn(BaseSchema):
    # Everything by default; what is missing is recorded lost.
    returned_quantity: int | None = Field(None, ge=0)
    condition_note: str | None = Field(None, max_length=2000)

    _strip = field_validator("condition_note", mode="before")(_strip)
