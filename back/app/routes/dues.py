"""Paying dues (F11, #292): Checkout for a plan, once or by subscription, and
the Stripe Customer Portal. Plans and periods are in `memberships.py`.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dues
from app.core import payments as rules
from app.core.dependencies import get_current_user
from app.core.stripe_client import StripeUnavailable
from app.db.database import get_session
from app.db.models import MembershipPlan, User
from app.schemas.dues import DuesCheckoutIn, RedirectOut

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/payment", tags=["payment"], dependencies=[Depends(get_current_user)]
)

_STRIPE_DOWN = HTTPException(
    status.HTTP_503_SERVICE_UNAVAILABLE, detail="Stripe is unavailable, try again later"
)


@router.post(
    "/dues/checkout",
    response_model=RedirectOut,
    summary="Pay my dues by card, once or by subscription: the Checkout URL",
)
async def dues_checkout(
    body: DuesCheckoutIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    plan = await session.get(MembershipPlan, body.plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Plan not found")
    try:
        url = await dues.start_checkout(session, current_user, plan, body.mode)
    except rules.PaymentConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(e))
    except rules.PaymentError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    except StripeUnavailable:
        raise _STRIPE_DOWN
    return RedirectOut(url=url)


@router.post(
    "/portal",
    response_model=RedirectOut,
    summary="The Stripe Customer Portal: update my card or cancel my subscription",
)
async def billing_portal(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    try:
        url = await dues.portal_url(session, current_user)
    except StripeUnavailable:
        raise _STRIPE_DOWN
    if url is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="No card payments to manage"
        )
    return RedirectOut(url=url)
