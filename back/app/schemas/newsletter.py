"""Schemas for newsletter consent and subscribers (F5)."""

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field

from app.schemas.classes import BaseSchema


class ConsentWording(BaseSchema):
    version: int
    text: str


class SubscriptionOut(BaseSchema):
    subscribed: bool
    # When the current status was set; null if the user never chose.
    since: datetime | None
    # The text the user agrees to by subscribing now.
    wording: ConsentWording


class SubscriptionUpdate(BaseSchema):
    subscribed: bool


class SubscribeRequest(BaseSchema):
    email: EmailStr
    name: str | None = Field(default=None, max_length=128)


class SubscriberOut(BaseSchema):
    id: int
    email: str
    name: str | None
    status: Literal["pending", "active"]
    created_at: datetime
    confirmed_at: datetime | None


class UnsubscribeResult(BaseSchema):
    unsubscribed: bool = True
