"""The Stripe webhook (F11): unauthenticated, verified by its signature.

It is the only way a card payment becomes `succeeded`. Its own module, because
every other `/payment` route requires a login on its router.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import payments
from app.core.stripe_client import InvalidSignature, StripeUnavailable, verify_event
from app.db.database import get_session

log = logging.getLogger(__name__)

router = APIRouter(prefix="/payment", tags=["payment"])

# Stripe's events are a few kilobytes; refuse anything far larger before parsing it.
MAX_BODY_BYTES = 256 * 1024


@router.post(
    "/webhook",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Stripe's events (signed with STRIPE_WEBHOOK_SECRET)",
)
async def stripe_webhook(
    request: Request, session: AsyncSession = Depends(get_session)
):
    payload = await request.body()
    if len(payload) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="Too large")
    try:
        event = verify_event(payload, request.headers.get("stripe-signature"))
    except InvalidSignature:
        log.warning("Refused a Stripe webhook with a bad signature")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Invalid signature")
    try:
        handled = await payments.handle_event(session, event)
    except (payments.RetryLater, StripeUnavailable) as e:
        # Unrecorded: Stripe delivers it again, and the handlers are idempotent.
        await session.rollback()
        log.info("Stripe event deferred: %s", type(e).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Retry later")
    if not handled:
        log.info("Stripe event already processed")
