"""Schemas for newsletter consent and subscribers (F5)."""

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field, field_validator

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


# --- writing and sending (part 2) ---


class Audience(BaseSchema):
    # Members who opted in and hold a current membership.
    members: bool = False
    # Opted-in members registered to any of these events.
    event_ids: list[int] = Field(default_factory=list, max_length=50)
    # Confirmed external subscribers.
    external: bool = False


def _one_line(v: str | None) -> str | None:
    # A mail header refuses line breaks: 422 here rather than a 500 when sending.
    if v is not None and any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise ValueError("The subject can't contain line breaks or control characters")
    return v


class NewsletterCreate(BaseSchema):
    subject: str = Field(default="", max_length=255)
    body_md: str = Field(default="", max_length=100_000)
    audience: Audience = Field(default_factory=Audience)

    _subject = field_validator("subject")(_one_line)


class NewsletterUpdate(BaseSchema):
    subject: str | None = Field(default=None, max_length=255)
    body_md: str | None = Field(default=None, max_length=100_000)
    audience: Audience | None = None

    _subject = field_validator("subject")(_one_line)


class NewsletterImageOut(BaseSchema):
    id: int
    filename: str
    content_type: str
    size: int
    # Write `![description](asset:<id>)` in the body to place it.
    markdown: str


NewsletterStatus = Literal["draft", "scheduled", "sending", "sent", "canceled", "failed"]


class NewsletterOut(BaseSchema):
    id: int
    author_id: int | None
    subject: str
    body_md: str
    audience: Audience
    status: NewsletterStatus
    scheduled_at: datetime | None
    sent_by: int | None
    started_at: datetime | None
    finished_at: datetime | None
    recipients_count: int | None
    sent_count: int | None
    failed_count: int | None
    created_at: datetime
    updated_at: datetime | None
    images: list[NewsletterImageOut] = []


class NewsletterSummary(BaseSchema):
    id: int
    subject: str
    status: NewsletterStatus
    scheduled_at: datetime | None
    finished_at: datetime | None
    recipients_count: int | None
    created_at: datetime


class ScheduleRequest(BaseSchema):
    at: datetime


class RenderedNewsletter(BaseSchema):
    subject: str
    html: str


class SendTestResult(BaseSchema):
    sent: bool
