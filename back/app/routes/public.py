"""Routes for people without an account yet: viewing and accepting an invitation (A2).

Rate-limited per client IP. An unknown, expired or revoked token gets the same
404, so a guessed token reveals nothing.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.accounts import EmailTaken, UsernameTaken, add_account, finish_account
from app.core.invitations import find_usable
from app.core.rate_limit import limiter
from app.core.roles import ROLE_MEMBER, RoleAssignmentError, set_roles
from app.core.tokens import RedisUnavailable, TokenStore, get_token_store
from app.db import get_session
from app.db.models import User
from app.routes.user import AUTH_BACKEND_DOWN, _issue_pair, _user_q
from app.schemas.classes import Token
from app.schemas.invitations import InvitationAccept, PublicInvitationOut

log = logging.getLogger(__name__)

router = APIRouter(prefix="/public", tags=["public"])

INVALID = HTTPException(
    status.HTTP_404_NOT_FOUND, detail="This invitation is invalid or has expired"
)


@router.get(
    "/invitation/{token}",
    response_model=PublicInvitationOut,
    summary="What an invitation link is for: the invited email and who sent it",
)
@limiter.limit("10/minute")
async def view_invitation(
    request: Request, token: str, session: AsyncSession = Depends(get_session)
):
    invitation = await find_usable(session, token)
    if invitation is None:
        raise INVALID
    return PublicInvitationOut(
        email=invitation.email,
        inviter_firstname=invitation.inviter.firstname if invitation.inviter else None,
        expires_at=invitation.expires_at,
    )


@router.post(
    "/invitation/{token}/accept",
    response_model=Token,
    status_code=status.HTTP_201_CREATED,
    summary="Create the account from an invitation, and log in",
)
@limiter.limit("10/minute")
async def accept_invitation(
    request: Request,
    token: str,
    body: InvitationAccept,
    session: AsyncSession = Depends(get_session),
    store: TokenStore = Depends(get_token_store),
):
    invitation = await find_usable(session, token)
    if invitation is None:
        raise INVALID

    try:
        # The invited address, never one from the body: following the emailed link
        # is what proves the invitee owns it.
        user = await add_account(
            session,
            username=body.username,
            firstname=body.firstname,
            name=body.name,
            password=body.password,
            mail=invitation.email,
            phone=body.phone,
            birth_date=body.birth_date,
        )
    except UsernameTaken:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Username already taken")
    except EmailTaken:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="An account already exists for this email"
        )

    invitation_id, roles, invited_by = invitation.id, list(invitation.roles or []), invitation.invited_by
    # Deleted on acceptance (GDPR): the account now holds the address.
    await session.delete(invitation)
    await session.commit()
    await finish_account(session, user)
    log.info("User %d joined through invitation %d", user.id, invitation_id)

    if roles:
        # Through set_roles, so the grant is audited (by the inviter) and notified.
        user = (await session.execute(_user_q().where(User.id == user.id))).scalars().one()
        try:
            await set_roles(session, user, [ROLE_MEMBER, *roles], changed_by=invited_by)
        except RoleAssignmentError:
            # A role deleted since the invitation: the account stays a member.
            log.warning("User %d: invited roles could not be granted", user.id)

    try:
        return await _issue_pair(user.id, store)
    except RedisUnavailable:
        # The account exists; the user can log in once redis is back.
        raise AUTH_BACKEND_DOWN
