"""Paid event tickets (F11, #302).

An event with an `event_prices` row is paid: `POST /event/{id}/register` answers
402 and members buy a ticket instead. A ticket checkout holds a seat until it is
paid or expires (capacity = registrations + open checkouts), checked under a row
lock on the event so two buyers can't take the last seat. The `ticket` payment
kind's `apply` registers the buyer; a full refund unregisters them.

When an event is cancelled, each card ticket is queued for a Stripe refund
(`core/refunds.py`, retried by the worker) before the event goes; tickets paid by
hand are left to the treasurers, who are told. A member unregistering gets no
automatic refund.
"""

import logging
from datetime import timedelta

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import messaging as chat
from app.core import payments, refunds
from app.core.notifications import notify_many
from app.core.stripe_client import StripeUnavailable, get_stripe
from app.core.worker import utcnow
from app.db.models import (
    Event,
    Payment,
    User,
    event_registrations,
)

log = logging.getLogger(__name__)

SOLD = ("succeeded", "partially_refunded")


def link(event_id: int) -> str:
    return f"/event/{event_id}"


async def lock_event(session: AsyncSession, event_id: int) -> bool:
    """Lock the event's row until the commit (MariaDB; SQLite has none)."""
    return (
        await session.scalar(
            select(Event.id).where(Event.id == event_id).with_for_update()
        )
        is not None
    )


async def is_full(session: AsyncSession, event: Event) -> bool:
    """No seat left; never, for an event without a limit."""
    if event.registrations_limits is None:
        return False
    return await seats_taken(session, event.id) >= event.registrations_limits


async def seats_taken(session: AsyncSession, event_id: int) -> int:
    """Registrations plus ticket checkouts still open."""
    registered = await session.scalar(
        select(func.count())
        .select_from(event_registrations)
        .where(event_registrations.c.event_id == event_id)
    )
    held = await session.scalar(
        select(func.count(Payment.id)).where(
            Payment.event_id == event_id,
            Payment.kind == "ticket",
            Payment.status == "pending",
            Payment.expires_at > utcnow(),
        )
    )
    return int(registered or 0) + int(held or 0)


async def is_registered(session: AsyncSession, event_id: int, user_id: int) -> bool:
    return (
        await session.scalar(
            select(event_registrations.c.user_id).where(
                event_registrations.c.event_id == event_id,
                event_registrations.c.user_id == user_id,
            )
        )
        is not None
    )


async def open_checkout(
    session: AsyncSession, event_id: int, user_id: int
) -> Payment | None:
    return await session.scalar(
        select(Payment).where(
            Payment.event_id == event_id,
            Payment.user_id == user_id,
            Payment.kind == "ticket",
            Payment.status == "pending",
        )
    )


async def start_checkout(session: AsyncSession, event: Event, user: User) -> str:
    """A pending ticket holding a seat, and its Checkout URL. Raises PaymentError,
    PaymentConflict (registered, full) or StripeUnavailable."""
    if event.price is None:
        raise payments.PaymentError("This event is free: register instead")
    if await is_registered(session, event.id, user.id):
        raise payments.PaymentConflict("Already registered")
    previous = await open_checkout(session, event.id, user.id)
    if previous is not None:
        # A buyer who closed the tab starts again: the old checkout goes.
        await payments.cancel(session, previous)
        if previous.stripe_checkout_session_id:
            try:
                await get_stripe().expire_checkout_session(
                    previous.stripe_checkout_session_id
                )
            except StripeUnavailable:
                # It expires on its own. Paid meanwhile, `_apply` refunds it.
                pass
    await lock_event(session, event.id)
    if await is_full(session, event):
        await session.rollback()
        raise payments.PaymentConflict("Event is full")
    payment = Payment(
        kind="ticket",
        method="stripe",
        status="pending",
        amount_cents=event.price.amount_cents,
        refunded_cents=0,
        user_id=user.id,
        description=f"Billet — {event.title}"[:255],
        event_id=event.id,
    )
    session.add(payment)
    await session.flush()
    return await payments.start_checkout(
        session,
        payment,
        success_path=f"{link(event.id)}?paid=1",
        cancel_path=link(event.id),
        customer_email=user.mail,
    )


# ---------------------------------------------------------------------------
# The `ticket` payment kind
# ---------------------------------------------------------------------------


async def _refund_unused(session: AsyncSession, payment: Payment, why: str) -> None:
    refunds.queue(session, payment)
    log.info("Ticket %d paid %s: refund queued", payment.id, why)


async def _apply(session: AsyncSession, payment: Payment) -> None:
    """Register the buyer, unless the ticket can't be used: the event was
    cancelled, the buyer already holds a seat (an old checkout paid as well), or
    an expired checkout was paid once the event filled up. Those go back."""
    if payment.user_id is None:
        return
    if payment.event_id is None or not await lock_event(session, payment.event_id):
        await _refund_unused(session, payment, "for a cancelled event")
        return
    if await is_registered(session, payment.event_id, payment.user_id):
        await _refund_unused(session, payment, "twice")
        return
    # This payment no longer counts as a held seat (it succeeded), so a checkout
    # that held one always fits.
    event = await session.get(Event, payment.event_id)
    if await is_full(session, event):
        await _refund_unused(session, payment, "for a full event")
        return
    await session.execute(
        insert(event_registrations).values(
            event_id=payment.event_id, user_id=payment.user_id
        )
    )
    await chat.sync_event_member(session, payment.event_id, payment.user_id)


async def _sold(session: AsyncSession, payment: Payment) -> bool:
    """Whether the buyer holds another paid ticket for the event."""
    return (
        await session.scalar(
            select(Payment.id).where(
                Payment.id != payment.id,
                Payment.kind == "ticket",
                Payment.event_id == payment.event_id,
                Payment.user_id == payment.user_id,
                Payment.status.in_(SOLD),
            )
        )
        is not None
    )


async def _undo(session: AsyncSession, payment: Payment) -> None:
    """A fully refunded ticket unregisters its buyer, unless another paid
    ticket gave them their seat (this one was refunded as a duplicate)."""
    if payment.user_id is None or payment.event_id is None:
        return
    if await _sold(session, payment):
        return
    await session.execute(
        delete(event_registrations).where(
            event_registrations.c.event_id == payment.event_id,
            event_registrations.c.user_id == payment.user_id,
        )
    )
    await chat.sync_event_member(session, payment.event_id, payment.user_id)


async def _after(session: AsyncSession, payment: Payment) -> None:
    if payment.user_id is None or payment.event_id is None:
        return
    title = payment.description.removeprefix("Billet — ")
    if await refunds.is_queued(session, payment.id):
        text = f"Paiement remboursé : ce billet ne peut pas être utilisé ({title})"
    else:
        text = f"Billet confirmé : {title}"
    await notify_many(session, [payment.user_id], text, link=link(payment.event_id))


async def _manual(session: AsyncSession, t: payments.ManualTarget) -> payments.Prepared:
    if t.user_id is None or t.event_id is None:
        raise payments.PaymentError("A ticket needs user_id and event_id")
    event = await session.get(Event, t.event_id)
    if event is None or event.price is None:
        raise payments.PaymentError("Tickets are for an existing paid event")
    if await is_registered(session, event.id, t.user_id):
        raise payments.PaymentConflict("Already registered")
    await lock_event(session, event.id)
    if await is_full(session, event):
        raise payments.PaymentConflict("Event is full")
    return payments.Prepared(
        description=f"Billet — {event.title}", amount_cents=event.price.amount_cents
    )


payments.payment_kind("ticket", apply=_apply, undo=_undo, after=_after, manual=_manual)


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------


async def cancel_event(session: AsyncSession, event_id: int) -> tuple[set[int], int]:
    """Before an event is deleted, in its transaction: queue a refund for each
    card ticket, cancel open checkouts, and detach the payments (their
    description keeps the title). Returns the ticket holders and how many tickets
    were paid by hand, which the treasurers refund themselves."""
    sold = (
        (
            await session.execute(
                select(Payment).where(
                    Payment.event_id == event_id,
                    Payment.kind == "ticket",
                    Payment.status.in_(SOLD + ("pending",)),
                )
            )
        )
        .scalars()
        .all()
    )
    holders, by_hand = set(), 0
    for p in sold:
        if p.status == "pending":
            await payments.cancel(session, p)
            continue
        if p.user_id is not None:
            holders.add(p.user_id)
        if p.method == "stripe":
            refunds.queue(session, p)
        else:
            by_hand += 1
    await session.execute(
        update(Payment).where(Payment.event_id == event_id).values(event_id=None)
    )
    # The price goes with the event (its relationship cascades).
    return holders, by_hand


async def tell_by_hand(session: AsyncSession, title: str, count: int) -> None:
    if count:
        await refunds.tell_finance(
            session,
            f"« {title} » est annulé : {count} billet(s) payé(s) à la main à rembourser",
        )
