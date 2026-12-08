"""Payment requests (F11, #310): the treasurer asks chosen members, or anyone
with a public link, for money. Members pay theirs here; the public link's routes
are in `public.py`. The rules are in `core/payment_requests.py`.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import payment_requests as rules
from app.core import payments
from app.core.dependencies import get_current_user, require_roles
from app.core.mail import FRONTEND_URL
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import FINANCE_ROLES
from app.core.stripe_client import StripeUnavailable
from app.core.worker import utcnow
from app.db.database import get_session
from app.db.models import Payment, PaymentRequest, PaymentRequestTarget, User
from app.schemas.classes import Page
from app.schemas.dues import RedirectOut
from app.schemas.members import MemberCard
from app.schemas.payment_requests import (
    RequestCheckoutIn,
    RequestIn,
    RequestOut,
    RequestUpdate,
    TargetOut,
)

log = logging.getLogger(__name__)

finance = require_roles(*FINANCE_ROLES)
router = APIRouter(
    prefix="/payment/request",
    tags=["payment"],
    dependencies=[Depends(get_current_user)],
)


def _is_finance(user: User) -> bool:
    return any(r.name in FINANCE_ROLES for r in user.roles)


def public_url(token: str | None) -> str | None:
    return f"{FRONTEND_URL}/pay/{token}" if token else None


async def _out(
    session: AsyncSession, r: PaymentRequest, user: User, detailed=False
) -> RequestOut:
    out = RequestOut(
        id=r.id,
        title=r.title,
        description=r.description,
        amount_cents=r.amount_cents,
        audience=r.audience,
        active=r.active,
        open=rules.is_open(r),
        expires_at=r.expires_at,
        max_payments=r.max_payments,
        created_at=r.created_at,
    )
    if r.audience == "members" and await rules.is_target(session, r.id, user.id):
        out.paid = await rules.has_paid(session, r.id, user.id)
    if _is_finance(user):
        out.public_url = public_url(r.public_token)
        out.payments_count = int(
            await session.scalar(
                select(func.count(Payment.id)).where(
                    Payment.request_id == r.id, Payment.status.in_(rules.PAID)
                )
            )
            or 0
        )
        out.collected_cents = await rules.collected(session, r.id)
        if detailed:
            targets = (
                await session.execute(
                    select(User)
                    .join(PaymentRequestTarget, PaymentRequestTarget.user_id == User.id)
                    .where(PaymentRequestTarget.request_id == r.id)
                    .order_by(User.name, User.firstname, User.id)
                )
            ).scalars()
            out.targets = [
                TargetOut(
                    member=MemberCard.model_validate(u),
                    paid=await rules.has_paid(session, r.id, u.id),
                )
                for u in targets
            ]
    return out


async def _page(session, stmt, limit, offset, user) -> dict:
    page = await paginate(session, stmt, limit, offset)
    page["items"] = [await _out(session, r, user) for r in page["items"]]
    return page


async def _get(session: AsyncSession, request_id: int, user: User) -> PaymentRequest:
    """The request, for finance roles and the members it asks; 404 otherwise."""
    r = await session.get(PaymentRequest, request_id)
    if r is None or not (
        _is_finance(user) or await rules.is_target(session, r.id, user.id)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Request not found")
    return r


async def _add_targets(
    session: AsyncSession, r: PaymentRequest, user_ids: list[int]
) -> list[int]:
    ids = set(user_ids)
    known = set(
        (await session.execute(select(User.id).where(User.id.in_(ids)))).scalars()
    )
    if known != ids:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown members in user_ids"
        )
    added = []
    for uid in sorted(ids):
        if not await rules.is_target(session, r.id, uid):
            session.add(PaymentRequestTarget(request_id=r.id, user_id=uid))
            added.append(uid)
    return added


def _error(e: payments.PaymentError) -> HTTPException:
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(e, payments.PaymentConflict)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(code, detail=str(e))


@router.get(
    "/me", response_model=Page[RequestOut], summary="Requests I still have to pay"
)
async def my_requests(
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    paid = select(Payment.request_id).where(
        Payment.user_id == current_user.id,
        Payment.kind == "request",
        Payment.status.in_(rules.PAID),
        Payment.request_id.is_not(None),
    )
    stmt = (
        select(PaymentRequest)
        .join(
            PaymentRequestTarget, PaymentRequestTarget.request_id == PaymentRequest.id
        )
        .where(
            PaymentRequestTarget.user_id == current_user.id,
            PaymentRequest.active.is_(True),
            PaymentRequest.expires_at.is_(None)
            | (PaymentRequest.expires_at > utcnow()),
            PaymentRequest.id.not_in(paid),
        )
        .order_by(PaymentRequest.created_at.desc(), PaymentRequest.id.desc())
    )
    return await _page(session, stmt, limit, offset, current_user)


@router.get(
    "/",
    response_model=Page[RequestOut],
    summary="Every request (treasurer or admin)",
    dependencies=[Depends(finance)],
)
async def list_requests(
    active: bool | None = None,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = select(PaymentRequest).order_by(
        PaymentRequest.created_at.desc(), PaymentRequest.id.desc()
    )
    if active is not None:
        stmt = stmt.where(PaymentRequest.active.is_(active))
    return await _page(session, stmt, limit, offset, current_user)


@router.post(
    "/",
    response_model=RequestOut,
    status_code=status.HTTP_201_CREATED,
    summary="Ask chosen members, or anyone with a link, for money (treasurer or admin)",
)
async def create_request(
    body: RequestIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    r = PaymentRequest(
        created_by=current_user.id,
        **body.model_dump(exclude={"user_ids"}),
        public_token=rules.new_token() if body.audience == "public" else None,
        active=True,
    )
    session.add(r)
    await session.flush()
    added = await _add_targets(session, r, body.user_ids)
    await session.commit()
    await session.refresh(r)
    log.info("User %d created payment request %d", current_user.id, r.id)
    await rules.notify_targets(session, r, added, current_user.id)
    return await _out(session, r, current_user, detailed=True)


@router.get(
    "/{request_id}",
    response_model=RequestOut,
    summary="One request; who paid, for finance",
)
async def get_request(
    request_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    r = await _get(session, request_id, current_user)
    return await _out(session, r, current_user, detailed=True)


@router.put(
    "/{request_id}",
    response_model=RequestOut,
    summary="Edit, close or reopen a request (treasurer or admin)",
)
async def update_request(
    request_id: int,
    body: RequestUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    r = await _get(session, request_id, current_user)
    changes = body.model_dump(exclude_unset=True, exclude={"add_user_ids"})
    if "amount_cents" in changes and changes["amount_cents"] != r.amount_cents:
        if await rules.collected(session, r.id) or await session.scalar(
            select(Payment.id).where(Payment.request_id == r.id).limit(1)
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="Someone already paid: the amount stays",
            )
    if body.add_user_ids and r.audience != "members":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A public request has no members",
        )
    if "active" in changes and changes["active"] != r.active:
        r.closed_at = None if changes["active"] else utcnow()
    for key, value in changes.items():
        setattr(r, key, value)
    added = await _add_targets(session, r, body.add_user_ids)
    await session.commit()
    await session.refresh(r)
    log.info("User %d edited payment request %d", current_user.id, r.id)
    await rules.notify_targets(session, r, added, current_user.id)
    return await _out(session, r, current_user, detailed=True)


@router.delete(
    "/{request_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a request nobody paid (treasurer or admin); close the others",
)
async def delete_request(
    request_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    r = await _get(session, request_id, current_user)
    if await session.scalar(
        select(Payment.id)
        .where(Payment.request_id == r.id, Payment.status.in_(payments.RECORDED))
        .limit(1)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Someone paid: close it instead"
        )
    await rules.delete_requests(session, [r.id])
    await session.commit()
    log.info("User %d deleted payment request %d", current_user.id, request_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{request_id}/checkout",
    response_model=RedirectOut,
    summary="Pay a request addressed to me: the Checkout URL",
)
async def pay_request(
    request_id: int,
    body: RequestCheckoutIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    r = await session.get(PaymentRequest, request_id)
    if r is None or (
        r.audience == "members"
        and not await rules.is_target(session, r.id, current_user.id)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Request not found")
    try:
        url = await rules.start_checkout(
            session,
            r,
            body.amount_cents,
            user=current_user,
            success_path=f"{rules.link(r.id)}?paid=1",
            cancel_path=rules.link(r.id),
        )
    except payments.PaymentError as e:
        await session.rollback()
        raise _error(e)
    except StripeUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe is unavailable, try again later",
        )
    return RedirectOut(url=url)
