"""Paid event tickets (F11, #302): the price, buying a ticket, and the ticket list.
Registration itself stays in `events.py`; the rules are in `core/tickets.py`.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import payments
from app.core import tickets as rules
from app.core.dependencies import get_current_user
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import FINANCE_ROLES
from app.core.stripe_client import StripeUnavailable
from app.db.database import get_session
from app.db.models import EventPrice, Payment, User
from app.routes.events import _is_organiser, _load
from app.schemas.classes import Page
from app.schemas.dues import RedirectOut
from app.schemas.members import MemberCard
from app.schemas.tickets import PriceIn, PriceOut, TicketOut

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/event", tags=["event"], dependencies=[Depends(get_current_user)]
)


async def _managed(session: AsyncSession, event_id: int, user: User):
    """The event, for its organisers and finance roles."""
    event = await _load(session, event_id)
    if not (
        _is_organiser(event, user) or any(r.name in FINANCE_ROLES for r in user.roles)
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Only the event's organisers and the treasurers can do this",
        )
    return event


@router.put(
    "/{event_id}/price",
    response_model=PriceOut,
    summary="Make an event paid, or change its price (organisers, finance)",
)
async def set_price(
    event_id: int,
    body: PriceIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _managed(session, event_id, current_user)
    if event.price is None:
        event.price = EventPrice(event_id=event.id, amount_cents=body.amount_cents)
    else:
        event.price.amount_cents = body.amount_cents
    await session.commit()
    log.info("User %d priced event %d", current_user.id, event.id)
    return PriceOut(event_id=event.id, amount_cents=body.amount_cents)


@router.delete(
    "/{event_id}/price",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Make a paid event free again, while no ticket is sold (organisers, finance)",
)
async def remove_price(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _managed(session, event_id, current_user)
    sold = await session.scalar(
        select(Payment.id)
        .where(
            Payment.event_id == event.id,
            Payment.kind == "ticket",
            Payment.status.in_(rules.SOLD + ("pending",)),
        )
        .limit(1)
    )
    if sold is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Tickets were sold: refund them first"
        )
    if event.price is not None:
        await session.delete(event.price)
        await session.commit()
        log.info("User %d made event %d free", current_user.id, event.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{event_id}/checkout",
    response_model=RedirectOut,
    summary="Buy a ticket: holds a seat for 30 minutes and returns the Checkout URL",
)
async def buy_ticket(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _load(session, event_id)
    try:
        url = await rules.start_checkout(session, event, current_user)
    except payments.PaymentConflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(e))
    except payments.PaymentError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    except StripeUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe is unavailable, try again later",
        )
    return RedirectOut(url=url)


@router.get(
    "/{event_id}/tickets",
    response_model=Page[TicketOut],
    summary="Who paid for a ticket, how, and refunds (organisers, finance)",
)
async def list_tickets(
    event_id: int,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    await _managed(session, event_id, current_user)
    stmt = (
        select(Payment)
        .where(
            Payment.event_id == event_id,
            Payment.kind == "ticket",
            Payment.status.in_(payments.RECORDED),
        )
        .order_by(Payment.paid_at, Payment.id)
    )
    return await paginate(
        session,
        stmt,
        limit,
        offset,
        transform=lambda p: TicketOut(
            payment_id=p.id,
            member=MemberCard.model_validate(p.user) if p.user else None,
            payer_name=p.payer_name,
            method=p.method,
            status=p.status,
            amount_cents=p.amount_cents,
            refunded_cents=p.refunded_cents,
            paid_at=p.paid_at,
        ),
    )
