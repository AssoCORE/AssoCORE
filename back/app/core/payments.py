"""Payments (F11): one model, one fulfilment path.

Every payment, by card or by hand, ends in `succeed()`, which runs `fulfil()`:
the only code that turns money received into its effect (a membership period, a
ticket's registration, a request marked paid…). A cash payment and a card payment
therefore have exactly the same result. Each kind of payment plugs its effect in
with `payment_kind()`; the features that sell something (dues #292, tickets #302,
donations #307, requests #310, invoices #316) register theirs.

A Stripe payment becomes `succeeded` only through the signed webhook, found by
its Checkout session or invoice ID, never by anything the client sent: success
redirect URLs decide nothing. Amounts are computed on the server from what is
sold; the only amounts a client chooses are free-amount donations and requests,
within `PAYMENT_MIN_CENTS`..`PAYMENT_MAX_CENTS`.

A full refund undoes the effect (`undo`); a partial one changes nothing else.
Dashboard refunds reach us through `charge.refunded`, which carries the total
refunded so far: recording totals rather than increments makes it idempotent.
"""

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Awaitable, Callable

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.finance import current_fiscal_year
from app.core.mail import FRONTEND_URL
from app.core.stripe_client import StripeUnavailable, get_stripe
from app.core.worker import poller, utcnow
from app.db.models import Payment, StripeEvent, User

log = logging.getLogger(__name__)

PAYMENT_MIN_CENTS = int(os.getenv("PAYMENT_MIN_CENTS", "100"))
PAYMENT_MAX_CENTS = int(os.getenv("PAYMENT_MAX_CENTS", "1000000"))
# Stripe's minimum for a Checkout session. A pending payment holds what it buys
# (a seat) until then.
CHECKOUT_LIFETIME = timedelta(minutes=30)
# Stripe retries a webhook for up to 3 days: remembering events for 30 is plenty.
STRIPE_EVENT_RETENTION = timedelta(days=30)
UNPAID = ("pending", "failed", "canceled")
# What a succeeded payment can become: all of them are accounting records.
RECORDED = ("succeeded", "refunded", "partially_refunded")
MANUAL_METHODS = ("cash", "cheque", "transfer")


class PaymentError(ValueError):
    """A payment the rules refuse; the routes answer 422 or 409 with its message."""


class PaymentConflict(PaymentError):
    pass


class RetryLater(Exception):
    """A webhook handler can't act yet (an event ahead of the one it depends on):
    the webhook answers 503, and Stripe delivers the event again later."""


# ---------------------------------------------------------------------------
# Kinds
# ---------------------------------------------------------------------------

Hook = Callable[[AsyncSession, Payment], Awaitable[None]]


@dataclass(frozen=True)
class ManualTarget:
    """What a treasurer records by hand: the kind's fields from the request."""

    user_id: int | None
    payer_name: str | None
    payer_email: str | None
    plan_id: int | None
    event_id: int | None
    request_id: int | None


@dataclass(frozen=True)
class Prepared:
    """What a kind makes of a manual payment's target."""

    description: str
    # Fixed by what is sold (a plan, an event…), or None when the amount is free.
    amount_cents: int | None = None


@dataclass(frozen=True)
class PaymentKind:
    name: str
    # In the caller's transaction, once per payment (`fulfilled_at`).
    apply: Hook | None = None
    # On a full refund, in the caller's transaction.
    undo: Hook | None = None
    # After the commit, best-effort: mail, notifications. Must not raise.
    after: Hook | None = None
    # Validates a manual payment's target (raise PaymentError) and describes it;
    # None when this kind can't be recorded by hand.
    manual: Callable[[AsyncSession, ManualTarget], Awaitable[Prepared]] | None = None


_kinds: dict[str, PaymentKind] = {}


def payment_kind(name: str, **hooks) -> PaymentKind:
    kind = PaymentKind(name, **hooks)
    _kinds[name] = kind
    return kind


def kind_of(name: str) -> PaymentKind | None:
    return _kinds.get(name)


# Work every payment needs whatever its kind (F10's receipts and credit notes),
# registered by its module so this one imports none of them. Both run in the
# caller's transaction.
FulfilHook = Callable[[AsyncSession, Payment], Awaitable[None]]
# Given the amount newly refunded.
RefundHook = Callable[[AsyncSession, Payment, int], Awaitable[None]]
_fulfil_hooks: list[FulfilHook] = []
_refund_hooks: list[RefundHook] = []


def on_fulfil(hook: FulfilHook) -> FulfilHook:
    """Run `hook` once per payment, after its kind's `apply`. Usable as a decorator."""
    _fulfil_hooks.append(hook)
    return hook


def on_refund(hook: RefundHook) -> RefundHook:
    """Run `hook` at each refund, full or partial, with the amount just refunded."""
    _refund_hooks.append(hook)
    return hook


# Donations register their kind in `core/donations.py`.


async def _manual_invoice(session: AsyncSession, t: ManualTarget) -> Prepared:
    if not t.payer_name:
        raise PaymentError("An invoice payment needs the payer's name")
    return Prepared(description=f"Facture — {t.payer_name}")


# Any money from a third party (a sponsor's transfer, a paid invoice) is an
# `invoice` payment, so the budget's income and the payments never disagree.
# F10 (#316) links them to the invoices it issues.
payment_kind("invoice", manual=_manual_invoice)


def check_free_amount(amount_cents: int | None) -> int:
    if amount_cents is None:
        raise PaymentError("An amount is required")
    if not PAYMENT_MIN_CENTS <= amount_cents <= PAYMENT_MAX_CENTS:
        raise PaymentError(
            f"The amount must be between {PAYMENT_MIN_CENTS} and {PAYMENT_MAX_CENTS} cents"
        )
    return amount_cents


# ---------------------------------------------------------------------------
# The lifecycle
# ---------------------------------------------------------------------------


_PAYMENT_COLUMNS = [c.key for c in Payment.__table__.columns]


async def locked(session: AsyncSession, payment_id: int) -> Payment | None:
    """The payment, its row locked until the commit (MariaDB; SQLite has none):
    a webhook and a treasurer, or two deliveries, never act on it at once."""
    # Lock by ID, then refresh only the payment's own columns: re-reading the row
    # with populate_existing would also reset the eagerly loaded payer, who may
    # be the caller, and with them the roles the request has loaded.
    if (
        await session.scalar(
            select(Payment.id).where(Payment.id == payment_id).with_for_update()
        )
        is None
    ):
        return None
    payment = await session.get(Payment, payment_id)
    await session.refresh(payment, _PAYMENT_COLUMNS)
    return payment


async def fulfil(session: AsyncSession, payment: Payment) -> bool:
    """Apply the payment's effect, once. Doesn't commit. Returns whether it ran."""
    if payment.fulfilled_at is not None:
        return False
    kind = kind_of(payment.kind)
    if kind is not None and kind.apply is not None:
        await kind.apply(session, payment)
    payment.fulfilled_at = utcnow()
    for hook in _fulfil_hooks:
        await hook(session, payment)
    return True


async def _after(session: AsyncSession, payment: Payment) -> None:
    kind = kind_of(payment.kind)
    if kind is None or kind.after is None:
        return
    try:
        await kind.after(session, payment)
    except Exception:
        log.warning(
            "After-payment step failed for payment %d", payment.id, exc_info=True
        )


async def succeed(
    session: AsyncSession, payment: Payment, paid_at: datetime | None = None
) -> bool:
    """Mark a pending (or expired) payment as paid, fulfil it, commit, then run
    its after-step. Returns False when it had already succeeded."""
    if payment.status not in ("pending", "canceled", "failed"):
        return False
    paid_at = paid_at or utcnow()
    payment.status, payment.paid_at = "succeeded", paid_at
    payment.expires_at = None
    payment.fiscal_year = await current_fiscal_year(session, paid_at.date())
    await fulfil(session, payment)
    await session.commit()
    log.info("Payment %d succeeded", payment.id)
    await _after(session, payment)
    return True


async def cancel(session: AsyncSession, payment: Payment) -> bool:
    """A pending payment that won't be paid (its Checkout expired). No commit."""
    if payment.status != "pending":
        return False
    payment.status = "canceled"
    return True


async def record_refund(
    session: AsyncSession, payment: Payment, total_refunded: int
) -> bool:
    """Set how much of the payment has been refunded so far, undoing its effect
    once fully refunded. Totals only grow. No commit. Returns whether it changed."""
    total = min(max(total_refunded, payment.refunded_cents), payment.amount_cents)
    if total == payment.refunded_cents or payment.status not in RECORDED:
        return False
    delta = total - payment.refunded_cents
    payment.refunded_cents = total
    if total == payment.amount_cents:
        payment.status = "refunded"
        kind = kind_of(payment.kind)
        if payment.fulfilled_at is not None and kind is not None and kind.undo:
            await kind.undo(session, payment)
    else:
        payment.status = "partially_refunded"
    for hook in _refund_hooks:
        await hook(session, payment, delta)
    return True


async def refund(
    session: AsyncSession, payment_id: int, amount_cents: int | None, by: int | None
) -> Payment:
    """Refund a payment, all of what is left by default. Card payments go back
    through Stripe; manual ones only record that the money was returned off-platform.
    `by` is who asked, None for the worker."""
    payment = await locked(session, payment_id)
    if payment is None:
        raise LookupError(payment_id)
    if payment.status not in ("succeeded", "partially_refunded"):
        raise PaymentConflict(f"A {payment.status} payment can't be refunded")
    left = payment.amount_cents - payment.refunded_cents
    amount = left if amount_cents is None else amount_cents
    if not 0 < amount <= left:
        raise PaymentError(f"At most {left} cents can still be refunded")
    if payment.method == "stripe":
        if not payment.stripe_payment_intent_id and payment.stripe_invoice_id:
            # A subscription's invoice whose webhook couldn't look it up.
            payment.stripe_payment_intent_id = (
                await get_stripe().invoice_payment_intent(payment.stripe_invoice_id)
            )
        if not payment.stripe_payment_intent_id:
            raise PaymentConflict("This card payment has no Stripe charge to refund")
        await get_stripe().refund(
            payment_intent_id=payment.stripe_payment_intent_id,
            amount_cents=amount,
            # The same refund retried (a double click) is made once.
            idempotency_key=f"refund-{payment.id}-{payment.refunded_cents}-{amount}",
        )
    await record_refund(session, payment, payment.refunded_cents + amount)
    await session.commit()
    if by is None:
        log.info("Refunded %d cents of payment %d", amount, payment.id)
    else:
        log.info("User %d refunded %d cents of payment %d", by, amount, payment.id)
    return payment


async def start_checkout(
    session: AsyncSession,
    payment: Payment,
    *,
    success_path: str,
    cancel_path: str,
    customer_email: str | None = None,
    customer_id: str | None = None,
    save_card: bool = False,
) -> str:
    """Open a Stripe Checkout for a pending payment that is already flushed, and
    commit it with its session. Returns the URL to send the payer to. Raises
    StripeUnavailable, after rolling back, when Stripe can't be reached.
    `save_card` keeps the card on the Customer `customer_id`, for a subscription."""
    payment.method, payment.status = "stripe", "pending"
    payment.expires_at = utcnow() + CHECKOUT_LIFETIME
    await session.flush()
    try:
        checkout = await get_stripe().create_checkout_session(
            amount_cents=payment.amount_cents,
            label=payment.description,
            success_url=f"{FRONTEND_URL}{success_path}",
            cancel_url=f"{FRONTEND_URL}{cancel_path}",
            expires_at=payment.expires_at,
            customer_email=customer_email,
            idempotency_key=f"checkout-{payment.id}",
            customer_id=customer_id,
            save_card=save_card,
        )
    except StripeUnavailable:
        await session.rollback()
        raise
    payment.stripe_checkout_session_id = checkout.id
    await session.commit()
    log.info("Payment %d opened a Stripe Checkout", payment.id)
    return checkout.url


def manual_paid_at(day: date) -> datetime:
    return datetime.combine(day, time())


async def income_by_kind(session: AsyncSession, fiscal_year: int) -> dict[str, int]:
    """Money received in a fiscal year (from `paid_at`), net of refunds, per kind."""
    rows = await session.execute(
        select(Payment.kind, func.sum(Payment.amount_cents - Payment.refunded_cents))
        .where(Payment.status.in_(RECORDED), Payment.fiscal_year == fiscal_year)
        .group_by(Payment.kind)
    )
    return {kind: int(total or 0) for kind, total in rows.all()}


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------

EventHandler = Callable[[AsyncSession, dict], Awaitable[None]]
_handlers: dict[str, list[EventHandler]] = {}


def on_stripe_event(event_type: str):
    """Register a handler for a Stripe event type. Handlers commit their own work
    and must be safe to run twice (a redelivery racing the first, or a retry after
    a later handler raised `RetryLater` or `StripeUnavailable`)."""

    def register(fn: EventHandler) -> EventHandler:
        _handlers.setdefault(event_type, []).append(fn)
        return fn

    return register


async def handle_event(session: AsyncSession, event: dict) -> bool:
    """Process a verified event once. Returns False for a redelivery."""
    if await session.get(StripeEvent, event["id"]) is not None:
        return False
    obj = event["data"]["object"]
    for handler in _handlers.get(event["type"], []):
        await handler(session, obj)
    session.add(StripeEvent(id=event["id"], type=event["type"][:100]))
    try:
        await session.commit()
    except Exception:
        # A concurrent delivery recorded it first: the handlers are idempotent.
        await session.rollback()
    return True


async def _by_session(session: AsyncSession, session_id: str) -> Payment | None:
    pid = await session.scalar(
        select(Payment.id).where(Payment.stripe_checkout_session_id == session_id)
    )
    return await locked(session, pid) if pid is not None else None


@on_stripe_event("checkout.session.completed")
async def _checkout_completed(session: AsyncSession, obj: dict) -> None:
    if obj.get("mode") != "payment" or obj.get("payment_status") != "paid":
        return  # subscriptions are paid through invoices (#292)
    payment = await _by_session(session, obj["id"])
    if payment is None:
        log.warning("Checkout completed for a session no payment knows")
        return
    payment.stripe_payment_intent_id = obj.get("payment_intent")
    if not await succeed(session, payment):
        await session.commit()


@on_stripe_event("checkout.session.expired")
async def _checkout_expired(session: AsyncSession, obj: dict) -> None:
    payment = await _by_session(session, obj["id"])
    if payment is not None and await cancel(session, payment):
        log.info("Payment %d expired", payment.id)
    await session.commit()


@on_stripe_event("charge.refunded")
async def _charge_refunded(session: AsyncSession, obj: dict) -> None:
    intent = obj.get("payment_intent")
    if not intent:
        return
    pid = await session.scalar(
        select(Payment.id).where(Payment.stripe_payment_intent_id == intent)
    )
    payment = await locked(session, pid) if pid is not None else None
    if payment is None:
        return
    if await record_refund(session, payment, int(obj.get("amount_refunded", 0))):
        log.info("Payment %d refunded from Stripe", payment.id)
    await session.commit()


# ---------------------------------------------------------------------------
# Worker: expiry and retention
# ---------------------------------------------------------------------------


async def expire_pending(session: AsyncSession, now: datetime | None = None) -> int:
    """Pending payments past `expires_at`: canceled, which releases what they held.
    Stripe's own `checkout.session.expired` usually comes first."""
    ids = list(
        (
            await session.execute(
                select(Payment.id).where(
                    Payment.status == "pending", Payment.expires_at < (now or utcnow())
                )
            )
        ).scalars()
    )
    for pid in ids:
        payment = await locked(session, pid)
        if payment is not None:
            await cancel(session, payment)
    await session.commit()
    return len(ids)


async def purge_unpaid(session: AsyncSession, days: int, now=None) -> int:
    """Payments never completed (failed, canceled, abandoned), `days` after creation."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    result = await session.execute(
        delete(Payment).where(
            Payment.status.in_(UNPAID),
            Payment.created_at < cutoff,
            # A pending one still open isn't abandoned yet.
            (Payment.status != "pending") | (Payment.expires_at < cutoff),
        )
    )
    await session.commit()
    return result.rowcount or 0


async def purge_accounting_records(
    session: AsyncSession, years: int, current_year: int
) -> int:
    """Payments whose fiscal year ended more than `years` years ago."""
    result = await session.execute(
        delete(Payment).where(
            Payment.status.in_(RECORDED), Payment.fiscal_year < current_year - years
        )
    )
    await session.commit()
    return result.rowcount or 0


async def purge_stripe_events(session: AsyncSession, now=None) -> int:
    result = await session.execute(
        delete(StripeEvent).where(
            StripeEvent.processed_at < (now or utcnow()) - STRIPE_EVENT_RETENTION
        )
    )
    await session.commit()
    return result.rowcount or 0


@poller("expire_pending_payments", every=timedelta(minutes=5))
async def _expire_pending(session: AsyncSession) -> int:
    return await expire_pending(session)


@poller("purge_payments", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    return (
        await purge_unpaid(session, s.payment_attempt_retention_days)
        + await purge_accounting_records(
            session, s.accounting_retention_years, await current_fiscal_year(session)
        )
        + await purge_stripe_events(session)
    )


# ---------------------------------------------------------------------------
# GDPR: export and erasure
# ---------------------------------------------------------------------------


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


@export_section("payments")
async def _export_payments(session: AsyncSession, user) -> list[dict]:
    """The user's payments. Who recorded a manual one is left out: another
    person's identifier."""
    rows = (
        await session.execute(
            select(Payment)
            .where(Payment.user_id == user.id)
            .order_by(Payment.created_at, Payment.id)
        )
    ).scalars()
    return [
        {
            "kind": p.kind,
            "method": p.method,
            "status": p.status,
            "amount_cents": p.amount_cents,
            "refunded_cents": p.refunded_cents,
            "description": p.description,
            "event_id": p.event_id,
            "plan_id": p.plan_id,
            "request_id": p.request_id,
            "note": p.note,
            "created_at": _iso(p.created_at),
            "paid_at": _iso(p.paid_at),
        }
        for p in rows
    ]


@erasure_step("payments")
async def _erase_payments(session: AsyncSession, user: User) -> None:
    """Attempts that never succeeded go. Paid ones are accounting records: they
    stay, detached from the account, with only the payer's name, as the law
    requires. Manual payments the user recorded stay, without their ID."""
    await session.execute(
        delete(Payment).where(Payment.user_id == user.id, Payment.status.in_(UNPAID))
    )
    await session.execute(
        update(Payment)
        .where(Payment.user_id == user.id, Payment.payer_name.is_(None))
        .values(payer_name=f"{user.firstname} {user.name}"[:255])
    )
    await session.execute(
        update(Payment).where(Payment.user_id == user.id).values(user_id=None)
    )
    await session.execute(
        update(Payment).where(Payment.recorded_by == user.id).values(recorded_by=None)
    )
