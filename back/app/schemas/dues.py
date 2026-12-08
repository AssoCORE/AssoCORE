"""Dues schemas (F11, #292): plans, membership periods, subscriptions."""

from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.core.payments import PAYMENT_MAX_CENTS
from app.schemas.classes import BaseSchema
from app.schemas.members import MemberCard

Billing = Literal["one_off", "subscription", "both"]
Period = Literal["fiscal_year", "rolling"]
Interval = Literal["month", "year"]
Mode = Literal["one_off", "subscription"]
MemberStatus = Literal["up_to_date", "expired", "never"]
# Stripe bills at most every 3 years.
MAX_MONTHS = 36


def _strip(v):
    return (v.strip() or None) if isinstance(v, str) else v


def check_period(period, interval, count) -> None:
    """Raise ValueError unless the period fields fit together."""
    if period == "fiscal_year":
        if interval is not None or count is not None:
            raise ValueError(
                "A fiscal_year plan has no rolling_interval or rolling_count"
            )
        return
    if interval is None or count is None:
        raise ValueError("A rolling plan needs rolling_interval and rolling_count")
    if count * (12 if interval == "year" else 1) > MAX_MONTHS:
        raise ValueError(f"A rolling plan lasts at most {MAX_MONTHS} months")


class PlanOut(BaseSchema):
    id: int
    name: str
    description: str | None
    amount_cents: int
    billing: Billing
    period: Period
    rolling_interval: Interval | None
    rolling_count: int | None
    active: bool


class PlanIn(BaseSchema):
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    amount_cents: int = Field(..., gt=0, le=PAYMENT_MAX_CENTS)
    billing: Billing = "one_off"
    period: Period = "fiscal_year"
    rolling_interval: Interval | None = None
    rolling_count: int | None = Field(None, ge=1, le=MAX_MONTHS)

    _strip = field_validator("name", "description", mode="before")(_strip)

    @model_validator(mode="after")
    def _period(self):
        check_period(self.period, self.rolling_interval, self.rolling_count)
        return self


class PlanUpdate(BaseSchema):
    """Keys left out are unchanged. Changing what a subscription bills (amount or
    period) makes a new Stripe Price for new subscribers; existing ones keep theirs."""

    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    amount_cents: int | None = Field(None, gt=0, le=PAYMENT_MAX_CENTS)
    billing: Billing | None = None
    period: Period | None = None
    rolling_interval: Interval | None = None
    rolling_count: int | None = Field(None, ge=1, le=MAX_MONTHS)
    active: bool | None = None

    _strip = field_validator("name", "description", mode="before")(_strip)

    @model_validator(mode="after")
    def _required_stay_set(self):
        for key in ("name", "amount_cents", "billing", "period", "active"):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f"{key} can't be null")
        return self


class MembershipOut(BaseSchema):
    id: int
    plan: str | None
    valid_from: date
    valid_until: date
    by_subscription: bool
    payment_id: int | None


class SubscriptionOut(BaseSchema):
    id: int
    plan: str | None
    status: str
    # When it next bills (or ends, with cancel_at_period_end).
    current_period_end: datetime | None
    cancel_at_period_end: bool


class MyMembership(BaseSchema):
    up_to_date: bool
    current: MembershipOut | None
    # Every period, newest first.
    periods: list[MembershipOut]
    subscription: SubscriptionOut | None
    # Whether the Stripe Customer Portal (card, cancellation) is available.
    can_manage_billing: bool


class MemberStatusOut(BaseSchema):
    member: MemberCard
    status: MemberStatus
    # The end of their last period.
    valid_until: date | None


class DuesCheckoutIn(BaseSchema):
    plan_id: int
    mode: Mode = "one_off"


class RedirectOut(BaseSchema):
    url: str
