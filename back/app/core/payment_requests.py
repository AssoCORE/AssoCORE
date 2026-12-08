"""Payment requests (F11, #310): money the treasurer asks for, from chosen members
or from anyone with a public link.

Whether a member paid is derived from their `request` payments: a succeeded (or
partly refunded) one. A full refund re-opens the request for them. A request is
open while it is active, before `expires_at`, and below `max_payments` (open
checkouts count, like a ticket's held seat, checked under a row lock).
"""

import logging
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import payments, refunds
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.notifications import notify_many
from app.core.stripe_client import StripeUnavailable, get_stripe
from app.core.worker import poller, utcnow
from app.db.models import Payment, PaymentRequest, PaymentRequestTarget, User

log = logging.getLogger(__name__)

PAID = ("succeeded", "partially_refunded")


def new_token() -> str:
    return secrets.token_urlsafe(24)


def link(request_id: int) -> str:
    return f"/payments/request/{request_id}"


def is_open(r: PaymentRequest, now: datetime | None = None) -> bool:
    return r.active and (r.expires_at is None or r.expires_at > (now or utcnow()))


async def is_target(session: AsyncSession, request_id: int, user_id: int) -> bool:
    return await session.get(PaymentRequestTarget, (request_id, user_id)) is not None


async def has_paid(
    session: AsyncSession, request_id: int, user_id: int, besides: int | None = None
) -> bool:
    """Whether the member paid the request, `besides` that payment."""
    return (
        await session.scalar(
            select(Payment.id)
            .where(
                Payment.request_id == request_id,
                Payment.user_id == user_id,
                Payment.kind == "request",
                Payment.status.in_(PAID),
                Payment.id != (besides or 0),
            )
            .limit(1)
        )
        is not None
    )


async def taken(session: AsyncSession, request_id: int) -> int:
    """Payments made, plus checkouts still open."""
    return int(
        await session.scalar(
            select(func.count(Payment.id)).where(
                Payment.request_id == request_id,
                Payment.kind == "request",
                Payment.status.in_(PAID)
                | ((Payment.status == "pending") & (Payment.expires_at > utcnow())),
            )
        )
        or 0
    )


async def collected(session: AsyncSession, request_id: int) -> int:
    return int(
        await session.scalar(
            select(
                func.coalesce(
                    func.sum(Payment.amount_cents - Payment.refunded_cents), 0
                )
            ).where(
                Payment.request_id == request_id,
                Payment.kind == "request",
                Payment.status.in_(payments.RECORDED),
            )
        )
        or 0
    )


def amount_for(r: PaymentRequest, chosen: int | None) -> int:
    """The request's amount, or the payer's within the bounds when it is free."""
    if r.amount_cents is None:
        return payments.check_free_amount(chosen)
    if chosen not in (None, r.amount_cents):
        raise payments.PaymentError(f"This request is for {r.amount_cents} cents")
    return r.amount_cents


async def check_can_pay(
    session: AsyncSession, r: PaymentRequest, user_id: int | None
) -> None:
    """Raise PaymentError or PaymentConflict unless one more payment fits.
    Locks the request's row until the commit (MariaDB)."""
    if not is_open(r):
        raise payments.PaymentConflict("This request is closed")
    if r.audience == "members":
        if user_id is None or not await is_target(session, r.id, user_id):
            raise payments.PaymentError("This request isn't addressed to you")
        if await has_paid(session, r.id, user_id):
            raise payments.PaymentConflict("Already paid")
    if r.max_payments is not None:
        await session.scalar(
            select(PaymentRequest.id).where(PaymentRequest.id == r.id).with_for_update()
        )
        if await taken(session, r.id) >= r.max_payments:
            raise payments.PaymentConflict(
                "This request has all the payments it wanted"
            )


async def start_checkout(
    session: AsyncSession,
    r: PaymentRequest,
    amount_cents: int | None,
    *,
    user: User | None = None,
    payer_name: str | None = None,
    payer_email: str | None = None,
    success_path: str,
    cancel_path: str,
) -> str:
    """A pending `request` payment and its Checkout URL. A member pays as
    themselves; a public payer leaves a name and an email."""
    amount = amount_for(r, amount_cents)
    if user is not None:
        # A member who closed the tab starts again.
        previous = await session.scalar(
            select(Payment).where(
                Payment.request_id == r.id,
                Payment.user_id == user.id,
                Payment.status == "pending",
            )
        )
        if previous is not None:
            await payments.cancel(session, previous)
            if previous.stripe_checkout_session_id:
                try:
                    await get_stripe().expire_checkout_session(
                        previous.stripe_checkout_session_id
                    )
                except StripeUnavailable:
                    # It expires on its own. Paid meanwhile, `_apply` refunds it.
                    pass
    await check_can_pay(session, r, user.id if user else None)
    payment = Payment(
        kind="request",
        method="stripe",
        status="pending",
        amount_cents=amount,
        refunded_cents=0,
        user_id=user.id if user else None,
        payer_name=None if user else payer_name,
        payer_email=None if user else payer_email,
        description=r.title[:255],
        request_id=r.id,
    )
    session.add(payment)
    await session.flush()
    return await payments.start_checkout(
        session,
        payment,
        success_path=success_path,
        cancel_path=cancel_path,
        customer_email=user.mail if user else payer_email,
    )


# ---------------------------------------------------------------------------
# The `request` payment kind
# ---------------------------------------------------------------------------


async def _apply(session: AsyncSession, payment: Payment) -> None:
    """Paid or not is derived from the payments themselves, so a payment that
    can't count goes back: its request was deleted, the member had already paid
    (an old checkout paid as well), or an expired checkout was paid once the
    request had all the payments it wanted."""
    r = (
        await session.get(PaymentRequest, payment.request_id)
        if payment.request_id
        else None
    )
    why = None
    if r is None:
        why = "for a deleted request"
    elif (
        r.audience == "members"
        and payment.user_id is not None
        and await has_paid(session, r.id, payment.user_id, besides=payment.id)
    ):
        why = "twice"
    elif r.max_payments is not None:
        await session.scalar(
            select(PaymentRequest.id).where(PaymentRequest.id == r.id).with_for_update()
        )
        # This payment counts already (it succeeded); one that held a place fits.
        if await taken(session, r.id) > r.max_payments:
            why = "beyond the payments wanted"
    if why and refunds.queue(session, payment):
        log.info("Request payment %d paid %s: refund queued", payment.id, why)


async def _after(session: AsyncSession, payment: Payment) -> None:
    if payment.user_id is None:
        return
    if await refunds.is_queued(session, payment.id):
        text = f"Paiement remboursé : il n'était plus attendu ({payment.description})"
    else:
        text = f"Paiement reçu : {payment.description}"
    await notify_many(
        session,
        [payment.user_id],
        text,
        link=link(payment.request_id) if payment.request_id else None,
    )


async def _manual(session: AsyncSession, t: payments.ManualTarget) -> payments.Prepared:
    r = await session.get(PaymentRequest, t.request_id) if t.request_id else None
    if r is None:
        raise payments.PaymentError("Give an existing request_id")
    if r.audience == "members":
        if t.user_id is None or not await is_target(session, r.id, t.user_id):
            raise payments.PaymentError("This member isn't asked by the request")
        if await has_paid(session, r.id, t.user_id):
            raise payments.PaymentConflict("Already paid")
    elif t.user_id is None and not t.payer_name:
        raise payments.PaymentError("Give user_id or the payer's name")
    return payments.Prepared(description=r.title, amount_cents=r.amount_cents)


# Nothing to undo: a refunded payment simply stops counting.
payments.payment_kind("request", apply=_apply, after=_after, manual=_manual)


async def notify_targets(
    session: AsyncSession, r: PaymentRequest, user_ids: list[int], by: int
) -> None:
    await notify_many(
        session,
        [i for i in user_ids if i != by],
        f"Paiement demandé : {r.title}",
        by,
        link=link(r.id),
    )


# ---------------------------------------------------------------------------
# Retention, export, erasure
# ---------------------------------------------------------------------------


async def delete_requests(session: AsyncSession, ids: list[int]) -> None:
    """Delete requests and their targets; their payments stay, detached (their
    description keeps the title). Doesn't commit."""
    if not ids:
        return
    await session.execute(
        update(Payment).where(Payment.request_id.in_(ids)).values(request_id=None)
    )
    await session.execute(
        delete(PaymentRequestTarget).where(PaymentRequestTarget.request_id.in_(ids))
    )
    await session.execute(delete(PaymentRequest).where(PaymentRequest.id.in_(ids)))


async def purge_closed(session: AsyncSession, months: int, now=None) -> int:
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    ids = list(
        (
            await session.execute(
                select(PaymentRequest.id).where(
                    (PaymentRequest.closed_at < cutoff)
                    | (PaymentRequest.expires_at < cutoff)
                )
            )
        ).scalars()
    )
    await delete_requests(session, ids)
    await session.commit()
    return len(ids)


@poller("purge_payment_requests", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    return await purge_closed(session, s.payment_request_retention_months)


@export_section("payment_requests")
async def _export(session: AsyncSession, user) -> list[dict]:
    """The requests addressed to the member (their payments are in `payments`)."""
    rows = (
        await session.execute(
            select(PaymentRequest)
            .join(
                PaymentRequestTarget,
                PaymentRequestTarget.request_id == PaymentRequest.id,
            )
            .where(PaymentRequestTarget.user_id == user.id)
            .order_by(PaymentRequest.created_at, PaymentRequest.id)
        )
    ).scalars()
    return [
        {
            "title": r.title,
            "amount_cents": r.amount_cents,
            "created_at": r.created_at.isoformat(),
            "paid": await has_paid(session, r.id, user.id),
        }
        for r in rows
    ]


@erasure_step("payment_requests")
async def _erase(session: AsyncSession, user: User) -> None:
    await session.execute(
        delete(PaymentRequestTarget).where(PaymentRequestTarget.user_id == user.id)
    )
    await session.execute(
        update(PaymentRequest)
        .where(PaymentRequest.created_by == user.id)
        .values(created_by=None)
    )
