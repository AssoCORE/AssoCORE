"""Queued refunds (F11): card payments that bought nothing, refunded by the worker.

A payment kind's `apply` queues one when the payment can't be used: a ticket for
a cancelled or full event, a second payment for what the payer already paid. A
Stripe call can fail, so each refund is a `payment_refunds` row the worker
retries; the row goes once the refund is made. Payments by hand aren't queued:
the treasurers return that money themselves.
"""

import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import payments
from app.core.notifications import notify_many
from app.core.stripe_client import StripeUnavailable
from app.core.worker import claim, fail, poller
from app.db.models import Payment, PaymentRefund

log = logging.getLogger(__name__)

REFUNDABLE = ("succeeded", "partially_refunded")


def queue(session: AsyncSession, payment: Payment) -> bool:
    """Queue a card payment for a full refund. No commit. Returns whether it was."""
    if payment.method != "stripe":
        return False
    session.add(PaymentRefund(payment_id=payment.id))
    return True


async def is_queued(session: AsyncSession, payment_id: int) -> bool:
    return (
        await session.scalar(
            select(PaymentRefund.id).where(PaymentRefund.payment_id == payment_id)
        )
        is not None
    )


async def tell_finance(session: AsyncSession, text: str) -> None:
    from app.core.expenses import finance_ids

    await notify_many(session, await finance_ids(session), text, link="/payments")


async def run(session: AsyncSession) -> int:
    """Make the queued refunds through Stripe. Returns how many were handled."""
    rows = await claim(session, PaymentRefund, batch=20)
    for row_id, payment_id in [(r.id, r.payment_id) for r in rows]:
        payment = await session.get(Payment, payment_id)
        if payment is None or payment.status not in REFUNDABLE:
            await session.execute(
                delete(PaymentRefund).where(PaymentRefund.id == row_id)
            )
            await session.commit()
            continue
        try:
            await payments.refund(session, payment_id, None, by=None)
        except (StripeUnavailable, payments.PaymentError) as e:
            # The rollback expires everything loaded: read the row again.
            await session.rollback()
            row = await session.get(PaymentRefund, row_id)
            await fail(session, row, e, base_delay=timedelta(minutes=5))
            if row.status == "failed":
                await tell_finance(
                    session, f"Remboursement impossible (paiement n° {payment_id})"
                )
            continue
        await session.execute(delete(PaymentRefund).where(PaymentRefund.id == row_id))
        await session.commit()
        log.info("Refunded payment %d from the queue", payment_id)
    return len(rows)


@poller("refund_unusable_payments", every=timedelta(minutes=1))
async def _refunds(session: AsyncSession) -> int:
    return await run(session)
