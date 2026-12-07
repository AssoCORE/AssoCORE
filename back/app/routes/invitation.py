"""Inviting people (A2): staff and admins. The public side is `routes/public.py`."""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.accounts import email_has_account
from app.core.dependencies import require_roles
from app.core.invitations import (
    PENDING,
    REVOKED,
    new_token,
    send_invitation,
    status_filter,
    status_of,
)
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_STAFF
from app.core.worker import utcnow
from app.db import get_session
from app.db.models import Invitation, Role, User
from app.schemas.classes import Page
from app.schemas.invitations import (
    BulkResult,
    BulkSkipped,
    InvitationBulk,
    InvitationCreate,
    InvitationOut,
)

log = logging.getLogger(__name__)

INVITERS = (ROLE_STAFF, ROLE_ADMIN)
inviter = require_roles(*INVITERS)

router = APIRouter(
    prefix="/invitation", tags=["invitations"], dependencies=[Depends(inviter)]
)

NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, detail="Invitation not found")
ACCOUNT_EXISTS = HTTPException(
    status.HTTP_409_CONFLICT, detail="An account already exists for this email"
)


def _out(invitation: Invitation) -> InvitationOut:
    return InvitationOut(
        id=invitation.id,
        email=invitation.email,
        roles=list(invitation.roles or []),
        status=status_of(invitation),
        invited_by=invitation.invited_by,
        expires_at=invitation.expires_at,
        revoked_at=invitation.revoked_at,
        created_at=invitation.created_at,
    )


async def _check_roles(session: AsyncSession, actor: User, roles: list[str]) -> list[str]:
    """The extra roles to grant: `member` dropped, the rest known and given by an admin."""
    extra = sorted(set(roles) - {ROLE_MEMBER})
    if not extra:
        return []
    if ROLE_ADMIN not in {r.name for r in actor.roles}:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only admins can invite with extra roles"
        )
    known = set(
        (await session.execute(select(Role.name).where(Role.name.in_(extra)))).scalars()
    )
    unknown = sorted(set(extra) - known)
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown role(s): {', '.join(unknown)}",
        )
    return extra


async def _has_pending(session: AsyncSession, email: str) -> bool:
    found = await session.execute(
        select(Invitation.id).where(Invitation.email == email, status_filter(PENDING))
    )
    return found.first() is not None


@router.post(
    "/",
    response_model=InvitationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Invite someone by email",
)
async def invite(
    body: InvitationCreate,
    background_tasks: BackgroundTasks,
    actor: User = Depends(inviter),
    session: AsyncSession = Depends(get_session),
):
    email = str(body.email)
    roles = await _check_roles(session, actor, body.roles)
    # Telling the inviter that an address has an account is fine: inviters are
    # trusted staff, not the public.
    if await email_has_account(session, email):
        raise ACCOUNT_EXISTS
    if await _has_pending(session, email):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This email already has a pending invitation: resend it instead",
        )

    invitation = Invitation(email=email, invited_by=actor.id, roles=roles)
    token = new_token(invitation)
    session.add(invitation)
    await session.commit()
    log.info("User %d created invitation %d", actor.id, invitation.id)

    background_tasks.add_task(
        send_invitation, invitation.id, email, token, actor.firstname
    )
    return _out(invitation)


@router.post(
    "/bulk",
    response_model=BulkResult,
    summary="Invite up to 200 people as members (start of the year)",
)
async def invite_bulk(
    body: InvitationBulk,
    background_tasks: BackgroundTasks,
    actor: User = Depends(inviter),
    session: AsyncSession = Depends(get_session),
):
    emails = [str(e) for e in body.emails]
    existing_accounts = set(
        (await session.execute(select(User.mail).where(User.mail.in_(emails)))).scalars()
    )
    already_invited = set(
        (
            await session.execute(
                select(Invitation.email).where(
                    Invitation.email.in_(emails), status_filter(PENDING)
                )
            )
        ).scalars()
    )

    skipped: list[BulkSkipped] = []
    created: list[tuple[Invitation, str]] = []
    seen: set[str] = set()
    for email in emails:
        if email in seen:
            skipped.append(BulkSkipped(email=email, reason="duplicate"))
        elif email in existing_accounts:
            skipped.append(BulkSkipped(email=email, reason="account_exists"))
        elif email in already_invited:
            skipped.append(BulkSkipped(email=email, reason="already_invited"))
        else:
            invitation = Invitation(email=email, invited_by=actor.id, roles=[])
            created.append((invitation, new_token(invitation)))
            session.add(invitation)
        seen.add(email)
    await session.commit()
    log.info("User %d invited %d people in bulk", actor.id, len(created))

    for invitation, token in created:
        background_tasks.add_task(
            send_invitation, invitation.id, invitation.email, token, actor.firstname
        )
    return BulkResult(invited=[_out(i) for i, _ in created], skipped=skipped)


@router.get("/", response_model=Page[InvitationOut], summary="List invitations")
async def list_invitations(
    status_: str | None = Query(
        default=None,
        alias="status",
        pattern="^(pending|expired|revoked)$",
        description="Only invitations in this state. Accepted ones are deleted at once",
    ),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Invitation).order_by(Invitation.created_at.desc(), Invitation.id.desc())
    if status_:
        stmt = stmt.where(status_filter(status_))
    return await paginate(session, stmt, limit, offset, transform=_out)


async def _get(session: AsyncSession, invitation_id: int) -> Invitation:
    invitation = await session.get(Invitation, invitation_id)
    if invitation is None:
        raise NOT_FOUND
    return invitation


@router.post(
    "/{invitation_id}/resend",
    response_model=InvitationOut,
    summary="Send a new link (the old one stops working)",
)
async def resend(
    invitation_id: int,
    background_tasks: BackgroundTasks,
    actor: User = Depends(inviter),
    session: AsyncSession = Depends(get_session),
):
    invitation = await _get(session, invitation_id)
    if status_of(invitation) == REVOKED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="The invitation was revoked: invite again"
        )
    # Resending grants the same roles again, so the same rule applies.
    await _check_roles(session, actor, list(invitation.roles or []))
    if await email_has_account(session, invitation.email):
        raise ACCOUNT_EXISTS

    token = new_token(invitation)
    await session.commit()
    log.info("User %d resent invitation %d", actor.id, invitation.id)
    background_tasks.add_task(
        send_invitation, invitation.id, invitation.email, token, actor.firstname
    )
    return _out(invitation)


@router.post(
    "/{invitation_id}/revoke",
    response_model=InvitationOut,
    summary="Cancel an invitation (its link stops working)",
)
async def revoke(
    invitation_id: int,
    actor: User = Depends(inviter),
    session: AsyncSession = Depends(get_session),
):
    invitation = await _get(session, invitation_id)
    if invitation.revoked_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Already revoked")
    invitation.revoked_at = utcnow()
    await session.commit()
    log.info("User %d revoked invitation %d", actor.id, invitation.id)
    return _out(invitation)
