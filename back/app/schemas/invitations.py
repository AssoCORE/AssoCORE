"""Schemas for invitations (A2)."""

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field

from app.core.invitations import BULK_MAX
from app.schemas.classes import BaseSchema, PasswordStr


class InvitationCreate(BaseSchema):
    email: EmailStr
    # Extra roles on top of `member`. Only admins may give any.
    roles: list[str] = Field(default_factory=list, max_length=32)


class InvitationBulk(BaseSchema):
    emails: list[EmailStr] = Field(min_length=1, max_length=BULK_MAX)


class InvitationOut(BaseSchema):
    id: int
    email: str
    roles: list[str]
    status: Literal["pending", "expired", "revoked"]
    # Null once the inviter's account is deleted.
    invited_by: int | None
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class BulkSkipped(BaseSchema):
    email: str
    reason: Literal["account_exists", "already_invited", "duplicate"]


class BulkResult(BaseSchema):
    invited: list[InvitationOut]
    skipped: list[BulkSkipped]


class PublicInvitationOut(BaseSchema):
    """What the acceptance page shows before the account exists."""

    email: str
    inviter_firstname: str | None
    expires_at: datetime


class InvitationAccept(BaseSchema):
    """The new account. The email is the invitation's: it can't be chosen."""

    username: str = Field(min_length=1, max_length=128)
    firstname: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    password: PasswordStr
    phone: str | None = Field(default=None, pattern=r"^\+?[1-9]\d{1,14}$")
    birth_date: datetime | None = None
    # The newsletter checkbox, unticked by default. Ticked, it logs an opt-in with
    # the current consent wording (F5).
    newsletter_opt_in: bool = False
