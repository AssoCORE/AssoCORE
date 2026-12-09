"""Routes for people without an account: accepting an invitation (A2), and
subscribing to or unsubscribing from the newsletter (F5).

Each is rate-limited per client IP. An unknown, expired or revoked token gets
the same 404, so a guessed token reveals nothing, and subscribing always answers
202, so it never tells whether an address is already known.
"""

import logging

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import donations, payment_requests, payments, tax_receipts
from app.core.accounts import EmailTaken, UsernameTaken, add_account, finish_account
from app.core.invitations import find_usable
from app.core.newsletter import (
    CURRENT_WORDING,
    NEWSLETTER_CONSENT_WORDING,
    confirm_subscription,
    request_subscription,
    send_confirmation,
    set_user_consent,
    unsubscribe,
)
from app.core.rate_limit import limiter
from app.core.settings import load_settings
from app.core.stripe_client import StripeUnavailable
from app.core.roles import ROLE_MEMBER, RoleAssignmentError, set_roles
from app.core.tokens import RedisUnavailable, TokenStore, get_token_store
from app.db import get_session
from app.db.models import PaymentRequest, User
from app.routes.user import AUTH_BACKEND_DOWN, _issue_pair, _user_q
from app.schemas.classes import Token
from app.schemas.dues import RedirectOut
from app.schemas.payment_requests import PublicCheckoutIn, PublicRequestOut
from app.schemas.payments import DonationIn, DonationOptionsOut
from app.schemas.invitations import InvitationAccept, PublicInvitationOut
from app.schemas.newsletter import ConsentWording, SubscribeRequest, UnsubscribeResult
from app.schemas.settings import NextcloudRetention

log = logging.getLogger(__name__)

router = APIRouter(prefix="/public", tags=["public"])


@router.get(
    "/nextcloud/retention",
    response_model=NextcloudRetention,
    summary="Nextcloud's trash, version and activity retention, in days",
)
@limiter.limit("30/minute")
async def nextcloud_retention(
    request: Request, session: AsyncSession = Depends(get_session)
):
    """Read by Nextcloud every 5 minutes (docker/nextcloud/hooks/20-retention.sh),
    which writes the values into its config.php: no Nextcloud API can, so the
    backend can't push them (#380). Public: the GDPR register publishes them too."""
    values = await load_settings(session)
    return NextcloudRetention(
        trash_days=values.nc_trash_retention_days,
        versions_days=values.nc_versions_retention_days,
        activity_days=values.nc_activity_retention_days,
    )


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

    invitation_id, roles, invited_by = (
        invitation.id,
        list(invitation.roles or []),
        invitation.invited_by,
    )
    # Deleted on acceptance (GDPR): the account now holds the address.
    await session.delete(invitation)
    if body.newsletter_opt_in:
        # Unticked by default; the consent log records the wording shown (F5).
        await set_user_consent(session, user.id, True, "invitation")
    await session.commit()
    await finish_account(session, user)
    log.info("User %d joined through invitation %d", user.id, invitation_id)

    if roles:
        # Through set_roles, so the grant is audited (by the inviter) and notified.
        user = (
            (await session.execute(_user_q().where(User.id == user.id))).scalars().one()
        )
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


# --- newsletter (F5) ---


@router.get(
    "/newsletter/wording",
    response_model=ConsentWording,
    summary="The consent text to show next to a newsletter checkbox",
)
async def newsletter_wording():
    return ConsentWording(
        version=CURRENT_WORDING, text=NEWSLETTER_CONSENT_WORDING[CURRENT_WORDING]
    )


@router.post(
    "/newsletter/subscribe",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Subscribe without an account: a confirmation email follows (double opt-in)",
)
@limiter.limit("5/minute")
async def newsletter_subscribe(
    request: Request,
    body: SubscribeRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
):
    """Always 202, whether the address is new, pending or already subscribed."""
    email = str(body.email)
    issued = await request_subscription(session, email, body.name)
    if issued is not None:
        subscriber_id, token = issued
        background_tasks.add_task(send_confirmation, subscriber_id, email, token)


@router.get(
    "/newsletter/confirm",
    summary="Confirm a subscription from its emailed link",
)
@limiter.limit("10/minute")
async def newsletter_confirm(
    request: Request,
    token: str = Query(max_length=128),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if await confirm_subscription(session, token) is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="This link is invalid or has expired"
        )
    return {"confirmed": True}


@router.post(
    "/newsletter/unsubscribe",
    response_model=UnsubscribeResult,
    summary="Unsubscribe with the link from a newsletter (RFC 8058 one-click, or the unsubscribe page)",
)
@limiter.limit("20/minute")
async def newsletter_unsubscribe(
    request: Request,
    token: str = Query(max_length=128),
    session: AsyncSession = Depends(get_session),
):
    # Mail clients doing a one-click unsubscribe POST this exact form body.
    one_click = b"List-Unsubscribe=One-Click" in await request.body()
    if not await unsubscribe(
        session, token, "one_click" if one_click else "unsubscribe_link"
    ):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Invalid unsubscribe link"
        )
    return UnsubscribeResult()


# ---------------------------------------------------------------------------
# Public payment links (F11, #310)
# ---------------------------------------------------------------------------


async def _public_request(session: AsyncSession, token: str) -> PaymentRequest:
    r = await session.scalar(
        select(PaymentRequest).where(
            PaymentRequest.public_token == token, PaymentRequest.audience == "public"
        )
    )
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown payment link")
    return r


@router.get(
    "/pay/{token}",
    response_model=PublicRequestOut,
    summary="What a public payment link asks for",
)
@limiter.limit("30/minute")
async def public_request(
    request: Request,
    token: str = Path(max_length=64),
    session: AsyncSession = Depends(get_session),
):
    r = await _public_request(session, token)
    return PublicRequestOut(
        title=r.title,
        description=r.description,
        amount_cents=r.amount_cents,
        open=payment_requests.is_open(r),
    )


@router.post(
    "/pay/{token}/checkout",
    response_model=RedirectOut,
    summary="Pay a public payment link: the Checkout URL. No account needed",
)
@limiter.limit("5/minute")
async def public_request_checkout(
    request: Request,
    body: PublicCheckoutIn,
    token: str = Path(max_length=64),
    session: AsyncSession = Depends(get_session),
):
    r = await _public_request(session, token)
    try:
        url = await payment_requests.start_checkout(
            session,
            r,
            body.amount_cents,
            payer_name=body.name,
            payer_email=str(body.email),
            success_path=f"/pay/{token}?paid=1",
            cancel_path=f"/pay/{token}",
        )
    except payments.PaymentError as e:
        await session.rollback()
        code = (
            status.HTTP_409_CONFLICT
            if isinstance(e, payments.PaymentConflict)
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(code, detail=str(e))
    except StripeUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe is unavailable, try again later",
        )
    return RedirectOut(url=url)


@router.get(
    "/donation/options",
    response_model=DonationOptionsOut,
    summary="What the donation form offers: a tax receipt or not",
)
@limiter.limit("30/minute")
async def donation_options(
    request: Request, session: AsyncSession = Depends(get_session)
) -> DonationOptionsOut:
    return DonationOptionsOut(
        tax_receipts=tax_receipts.offered(await load_settings(session))
    )


@router.post(
    "/donation/checkout",
    response_model=RedirectOut,
    summary="Give to the association: the Checkout URL. No account needed",
)
@limiter.limit("5/minute")
async def donation_checkout(
    request: Request,
    body: DonationIn,
    session: AsyncSession = Depends(get_session),
):
    try:
        url = await donations.start_checkout(
            session,
            body.amount_cents,
            body.name,
            str(body.email),
            body.message,
            body.address,
            body.is_company,
        )
    except payments.PaymentError as e:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    except StripeUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe is unavailable, try again later",
        )
    return RedirectOut(url=url)
