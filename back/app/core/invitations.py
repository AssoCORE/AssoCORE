"""Invitations (A2): accounts are created by invitation only.

Staff and admins invite an email address; the invitee opens the emailed link and
creates their account with that address, which also proves they own it. Only
admins may grant roles beyond `member`.

The token is single-use and stored only as its SHA-256 hash. An accepted
invitation is deleted at once; expired and revoked ones are deleted
`invitation_retention_days` after they ended.
"""

import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.mail import FRONTEND_URL, send_mail
from app.core.settings import load_settings
from app.core.worker import poller, utcnow
from app.db.models import Invitation

log = logging.getLogger(__name__)

INVITE_EXPIRE_DAYS = int(os.getenv("INVITE_EXPIRE_DAYS", "7"))
BULK_MAX = 200

PENDING, EXPIRED, REVOKED = "pending", "expired", "revoked"


def hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(invitation: Invitation, now: datetime | None = None) -> str:
    """Give `invitation` a fresh token and expiry; returns the token (never stored)."""
    token = secrets.token_urlsafe(32)
    invitation.token_hash = hash_invite_token(token)
    invitation.expires_at = (now or utcnow()) + timedelta(days=INVITE_EXPIRE_DAYS)
    invitation.revoked_at = None
    return token


def status_of(invitation: Invitation, now: datetime | None = None) -> str:
    if invitation.revoked_at is not None:
        return REVOKED
    if invitation.expires_at <= (now or utcnow()):
        return EXPIRED
    return PENDING


def status_filter(status: str, now: datetime | None = None):
    """SQL condition for one status, so lists filter in the query."""
    now = now or utcnow()
    if status == REVOKED:
        return Invitation.revoked_at.is_not(None)
    if status == EXPIRED:
        return (Invitation.revoked_at.is_(None)) & (Invitation.expires_at <= now)
    return (Invitation.revoked_at.is_(None)) & (Invitation.expires_at > now)


async def find_usable(session: AsyncSession, token: str) -> Invitation | None:
    """The pending invitation behind `token`, or None (unknown, expired or revoked:
    callers answer the same 404 for all three)."""
    invitation = (
        await session.execute(
            select(Invitation).where(Invitation.token_hash == hash_invite_token(token))
        )
    ).scalars().first()
    if invitation is None or status_of(invitation) != PENDING:
        return None
    return invitation


async def send_invitation(
    invitation_id: int, email: str, token: str, inviter_firstname: str | None
) -> None:
    """Email the invitation link. Runs after the response (`BackgroundTasks`)."""
    link = f"{FRONTEND_URL}/invitation?token={token}"
    who = inviter_firstname or "The association"
    body = (
        f"Hello,\n\n"
        f"{who} invites you to join the association on AssoCORE.\n\n"
        f"Create your account with the link below (valid for {INVITE_EXPIRE_DAYS} days):\n"
        f"{link}\n\n"
        f"If you weren't expecting this invitation, you can ignore this email: "
        f"without an answer, your address is deleted after the invitation expires.\n\n"
        f"— AssoCORE"
    )
    sent = await send_mail(
        to=email, subject="Your invitation to AssoCORE", body=body, purpose="invitation"
    )
    if not sent:
        log.error("Invitation %d email was not delivered", invitation_id)


async def purge_invitations(
    session: AsyncSession, days: int, now: datetime | None = None
) -> int:
    """Delete invitations revoked or expired more than `days` days ago."""
    now = now or utcnow()
    cutoff = now - timedelta(days=days)
    result = await session.execute(
        delete(Invitation).where(
            or_(
                Invitation.revoked_at < cutoff,
                (Invitation.revoked_at.is_(None)) & (Invitation.expires_at < cutoff),
            )
        )
    )
    await session.commit()
    return result.rowcount or 0


@poller("purge_invitations", every=timedelta(days=1))
async def _purge_invitations_daily(session: AsyncSession) -> int:
    days = (await load_settings(session)).invitation_retention_days
    return await purge_invitations(session, days)


@export_section("invitations_sent")
async def _export_invitations_sent(session: AsyncSession, user) -> list[dict]:
    """Invitations the user sent and that still exist. The addresses are ones the
    user typed and sees in the app's invitation list."""
    rows = (
        await session.execute(
            select(Invitation)
            .where(Invitation.invited_by == user.id)
            .order_by(Invitation.created_at, Invitation.id)
        )
    ).scalars()
    now = utcnow()
    return [
        {
            "email": i.email,
            "roles": list(i.roles or []),
            "status": status_of(i, now),
            "created_at": i.created_at.isoformat(),
        }
        for i in rows
    ]


@erasure_step("invitations")
async def _erase_inviter(session: AsyncSession, user) -> None:
    # The invitations belong to the people invited: they stay, without the inviter.
    await session.execute(
        update(Invitation).where(Invitation.invited_by == user.id).values(invited_by=None)
    )
