"""Dues (F11, #292): plans, membership periods, one-off and subscription dues.

A membership period is made only by the `dues` payment kind's `apply`, whatever
paid it: a one-off Checkout, a subscription's invoice, or cash recorded by the
treasurer. "Up to date" means a period covering today. A new period starts the day
after the member's last one ends (or on the payment day, once it has ended), so
renewing early loses nothing. A `fiscal_year` plan's period ends with the fiscal
year it starts in; a `rolling` one lasts `rolling_count` × `rolling_interval`.

Subscriptions:
- a rolling plan is a Checkout in `subscription` mode; each `invoice.paid` is a
  payment, whose period is the invoice's;
- a fiscal-year plan renews on the fiscal-year start, without proration. Checkout
  can't charge a full first period with such an anchor, so the first year is a
  one-off payment that saves the card, and once it is paid the webhook creates
  the subscription, anchored to the next fiscal-year start.

Former members (only the `member` role, no period for
`former_member_retention_months`) are warned by email 30 days before their account
is deleted. For an account that never had a period, the time counts from its
`membership_clocks` start, which exists only once the association uses dues.
"""

import calendar
import hashlib
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import payments
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.finance import fiscal_year_containing
from app.core.mail import FRONTEND_URL, send_mail
from app.core.notifications import notify_many
from app.core.roles import ROLE_MEMBER
from app.core.stripe_client import StripeUnavailable, get_stripe, row_key
from app.core.worker import poller, utcnow
from app.db.models import (
    FormerMemberWarning,
    Membership,
    MembershipClock,
    MembershipPlan,
    Payment,
    Role,
    StripeCustomer,
    StripeCustomerDeletion,
    Subscription,
    User,
)

log = logging.getLogger(__name__)

LINK = "/membership"
# Subscriptions that bill, or will: a member with one can't pay dues again.
LIVE = ("active", "trialing", "past_due", "unpaid")
# Stripe statuses after which a subscription bills no more.
ENDED = ("canceled", "incomplete_expired")
# A Checkout that never completed. Longer than Stripe's 3 days of webhook
# retries, so a fiscal-year subscription still being created isn't lost.
INCOMPLETE_LIFETIME = timedelta(days=4)
ENDED_SUBSCRIPTION_RETENTION = timedelta(days=30)
FORMER_MEMBER_WARNING = timedelta(days=30)


# ---------------------------------------------------------------------------
# Periods
# ---------------------------------------------------------------------------


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def period_for(
    plan: MembershipPlan, start: date, start_month: int
) -> tuple[date, date]:
    """The period a payment of `plan` buys from `start`, both days included."""
    if plan.period == "fiscal_year":
        return start, fiscal_year_containing(start, start_month).end
    months = plan.rolling_count * (12 if plan.rolling_interval == "year" else 1)
    return start, add_months(start, months) - timedelta(days=1)


async def last_until(session: AsyncSession, user_id: int) -> date | None:
    return await session.scalar(
        select(func.max(Membership.valid_until)).where(Membership.user_id == user_id)
    )


async def current(
    session: AsyncSession, user_id: int, today: date | None = None
) -> Membership | None:
    today = today or utcnow().date()
    return await session.scalar(
        select(Membership)
        .where(
            Membership.user_id == user_id,
            Membership.valid_from <= today,
            Membership.valid_until >= today,
        )
        .order_by(Membership.valid_until.desc())
        .limit(1)
    )


async def live_subscription(session: AsyncSession, user_id: int) -> Subscription | None:
    return await session.scalar(
        select(Subscription)
        .where(Subscription.user_id == user_id, Subscription.status.in_(LIVE))
        .limit(1)
    )


def _fr(day: date) -> str:
    return day.strftime("%d/%m/%Y")


# ---------------------------------------------------------------------------
# The `dues` payment kind
# ---------------------------------------------------------------------------


async def _apply(session: AsyncSession, payment: Payment) -> None:
    """One membership period per dues payment. A subscription invoice brings its
    own period (`payment.dues_period`, set by the webhook); otherwise it follows
    the member's last one."""
    from app.core.settings import load_settings

    if payment.user_id is None:
        return
    plan = (
        await session.get(MembershipPlan, payment.plan_id) if payment.plan_id else None
    )
    period = getattr(payment, "dues_period", None)
    if period is None:
        if plan is None:
            log.warning("Dues payment %d has no plan: no membership", payment.id)
            return
        paid = (payment.paid_at or utcnow()).date()
        last = await last_until(session, payment.user_id)
        start = max(paid, last + timedelta(days=1)) if last else paid
        s = await load_settings(session)
        period = period_for(plan, start, s.fiscal_year_start_month)
    session.add(
        Membership(
            user_id=payment.user_id,
            plan_id=payment.plan_id,
            valid_from=period[0],
            valid_until=period[1],
            payment_id=payment.id,
            subscription_id=getattr(payment, "dues_subscription_id", None),
        )
    )


async def _undo(session: AsyncSession, payment: Payment) -> None:
    """A full refund ends the period it paid for."""
    await session.execute(delete(Membership).where(Membership.payment_id == payment.id))


async def _after(session: AsyncSession, payment: Payment) -> None:
    if payment.user_id is None:
        return
    row = await session.scalar(
        select(Membership).where(Membership.payment_id == payment.id)
    )
    if row is not None:
        await notify_many(
            session,
            [payment.user_id],
            f"Cotisation enregistrée : adhésion valable jusqu'au {_fr(row.valid_until)}",
            link=LINK,
        )


async def _manual(session: AsyncSession, t: payments.ManualTarget) -> payments.Prepared:
    if t.user_id is None:
        raise payments.PaymentError("Dues are paid by a member: give user_id")
    plan = await session.get(MembershipPlan, t.plan_id) if t.plan_id else None
    if plan is None:
        raise payments.PaymentError("Dues need an existing plan_id")
    return payments.Prepared(
        description=f"Cotisation — {plan.name}", amount_cents=plan.amount_cents
    )


payments.payment_kind("dues", apply=_apply, undo=_undo, after=_after, manual=_manual)


# ---------------------------------------------------------------------------
# Stripe: customers, prices, checkouts
# ---------------------------------------------------------------------------


async def customer_for(session: AsyncSession, user: User) -> str:
    """The member's Stripe Customer, created and committed on first need. Stripe
    gets their email, nothing else."""
    row = await session.get(StripeCustomer, user.id)
    if row is not None:
        return row.customer_id
    cid = await get_stripe().create_customer(
        email=user.mail,
        # Users have no creation time: the email, which Stripe gets anyway, tells
        # this member from another database's member of the same ID (#422).
        idempotency_key=f"customer-{user.id}-"
        + hashlib.sha256((user.mail or "").encode()).hexdigest()[:16],
    )
    session.add(StripeCustomer(user_id=user.id, customer_id=cid))
    await session.commit()
    log.info("Created the Stripe customer of user %d", user.id)
    return cid


def stripe_interval(plan: MembershipPlan) -> tuple[str, int]:
    if plan.period == "fiscal_year":
        return "year", 1
    return plan.rolling_interval, plan.rolling_count


async def recurring_price(session: AsyncSession, plan: MembershipPlan) -> str:
    """The plan's recurring Stripe Price, created (with its Product) on first need."""
    if plan.stripe_recurring_price_id:
        return plan.stripe_recurring_price_id
    interval, count = stripe_interval(plan)
    price = await get_stripe().create_recurring_price(
        product_id=plan.stripe_product_id,
        name=plan.name,
        amount_cents=plan.amount_cents,
        interval=interval,
        interval_count=count,
        idempotency_key=f"plan-{plan.id}-{int(plan.updated_at.timestamp())}",
    )
    plan.stripe_product_id = price.product_id
    plan.stripe_recurring_price_id = price.price_id
    return price.price_id


def allows(plan: MembershipPlan, mode: str) -> bool:
    return plan.billing in (mode, "both")


async def start_checkout(
    session: AsyncSession, user: User, plan: MembershipPlan, mode: str
) -> str:
    """Open a Checkout for the plan, `one_off` or `subscription`. Returns its URL.
    Raises PaymentError (refused) or StripeUnavailable (after rolling back)."""
    if not plan.active:
        raise payments.PaymentError("This plan isn't offered any more")
    if not allows(plan, mode):
        raise payments.PaymentError(f"This plan isn't offered as {mode}")
    if await live_subscription(session, user.id) is not None:
        raise payments.PaymentConflict("Your dues are already paid by a subscription")
    back = f"{FRONTEND_URL}{LINK}"
    if mode == "subscription" and plan.period == "rolling":
        cid = await customer_for(session, user)
        price = await recurring_price(session, plan)
        sub = Subscription(user_id=user.id, plan_id=plan.id, status="incomplete")
        session.add(sub)
        await session.flush()
        try:
            checkout = await get_stripe().create_subscription_checkout(
                customer_id=cid,
                price_id=price,
                success_url=f"{back}?paid=1",
                cancel_url=back,
                expires_at=utcnow() + payments.CHECKOUT_LIFETIME,
                idempotency_key=row_key("subscription-checkout", sub.id, sub.created_at),
            )
        except StripeUnavailable:
            await session.rollback()
            raise
        sub.stripe_checkout_session_id = checkout.id
        await session.commit()
        log.info("User %d opened a subscription Checkout (%d)", user.id, sub.id)
        return checkout.url

    cid = await customer_for(session, user) if mode == "subscription" else None
    if mode == "subscription":
        # Fails now, rather than once the first year is paid.
        await recurring_price(session, plan)
    payment = Payment(
        kind="dues",
        method="stripe",
        status="pending",
        amount_cents=plan.amount_cents,
        refunded_cents=0,
        user_id=user.id,
        description=f"Cotisation — {plan.name}"[:255],
        plan_id=plan.id,
    )
    session.add(payment)
    await session.flush()
    url = await payments.start_checkout(
        session,
        payment,
        success_path=f"{LINK}?paid=1",
        cancel_path=LINK,
        customer_email=user.mail,
        customer_id=cid,
        save_card=cid is not None,
    )
    if cid is not None:
        session.add(
            Subscription(
                user_id=user.id,
                plan_id=plan.id,
                status="incomplete",
                stripe_checkout_session_id=payment.stripe_checkout_session_id,
            )
        )
        await session.commit()
    return url


async def portal_url(session: AsyncSession, user: User) -> str | None:
    row = await session.get(StripeCustomer, user.id)
    if row is None:
        return None
    return await get_stripe().portal_url(
        customer_id=row.customer_id, return_url=f"{FRONTEND_URL}{LINK}"
    )


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------


def _get(obj: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _ts(value: int | None) -> datetime | None:
    return (
        datetime.fromtimestamp(value, timezone.utc).replace(tzinfo=None)
        if value
        else None
    )


async def _by_checkout(session: AsyncSession, session_id: str) -> Subscription | None:
    return await session.scalar(
        select(Subscription).where(
            Subscription.stripe_checkout_session_id == session_id
        )
    )


async def _by_stripe_id(session: AsyncSession, sub_id: str) -> Subscription | None:
    return await session.scalar(
        select(Subscription).where(Subscription.stripe_subscription_id == sub_id)
    )


@payments.on_stripe_event("checkout.session.completed")
async def _checkout_completed(session: AsyncSession, obj: dict) -> None:
    sub = await _by_checkout(session, obj["id"])
    if sub is None or sub.stripe_subscription_id is not None:
        return
    if obj.get("mode") == "subscription":
        sub.stripe_subscription_id = obj.get("subscription")
        sub.status = "active"
        await session.commit()
        log.info("Subscription %d started", sub.id)
        return
    # A fiscal-year plan's first year, just paid (the payments handler ran first).
    payment = await session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == obj["id"])
    )
    if payment is None or payment.status != "succeeded":
        return
    until = await session.scalar(
        select(Membership.valid_until).where(Membership.payment_id == payment.id)
    )
    if until is None or sub.plan is None or not payment.stripe_payment_intent_id:
        log.warning("Subscription %d can't start: no paid first year", sub.id)
        return
    anchor = datetime.combine(until + timedelta(days=1), time(), timezone.utc)
    sub.stripe_subscription_id = await get_stripe().create_anchored_subscription(
        customer_id=(await session.get(StripeCustomer, sub.user_id)).customer_id,
        price_id=await recurring_price(session, sub.plan),
        anchor=anchor,
        payment_intent_id=payment.stripe_payment_intent_id,
        idempotency_key=row_key("subscription", sub.id, sub.created_at),
    )
    sub.status = "active"
    sub.current_period_end = anchor.replace(tzinfo=None)
    await session.execute(
        update(Membership)
        .where(Membership.payment_id == payment.id)
        .values(subscription_id=sub.id)
    )
    await session.commit()
    log.info("Subscription %d starts on the next fiscal year", sub.id)


@payments.on_stripe_event("checkout.session.expired")
async def _checkout_expired(session: AsyncSession, obj: dict) -> None:
    sub = await _by_checkout(session, obj["id"])
    if sub is not None and sub.status == "incomplete":
        await session.delete(sub)
        await session.commit()


async def _invoice_subscription(
    session: AsyncSession, obj: dict
) -> Subscription | None:
    """The subscription an invoice bills, or None when it isn't a subscription's.
    Raises `payments.RetryLater` when it comes before its Checkout's completion."""
    sub_id = _get(obj, "parent", "subscription_details", "subscription") or obj.get(
        "subscription"
    )
    if isinstance(sub_id, dict):
        sub_id = sub_id.get("id")
    if not sub_id:
        return None
    sub = await _by_stripe_id(session, sub_id)
    if sub is not None:
        return sub
    # `invoice.paid` may come before `checkout.session.completed`: the customer,
    # which we created, says whose open Checkout it is.
    customer = await session.scalar(
        select(StripeCustomer).where(StripeCustomer.customer_id == obj.get("customer"))
    )
    if customer is None:
        log.warning("Invoice for a subscription no member has")
        return None
    sub = await session.scalar(
        select(Subscription)
        .where(
            Subscription.user_id == customer.user_id,
            Subscription.stripe_subscription_id.is_(None),
            Subscription.status == "incomplete",
        )
        .order_by(Subscription.id.desc())
        .limit(1)
    )
    if sub is None:
        raise payments.RetryLater("invoice before its Checkout")
    sub.stripe_subscription_id = sub_id
    return sub


@payments.on_stripe_event("invoice.paid")
async def _invoice_paid(session: AsyncSession, obj: dict) -> None:
    amount = int(obj.get("amount_paid") or 0)
    if amount <= 0 or await session.scalar(
        select(Payment.id).where(Payment.stripe_invoice_id == obj["id"])
    ):
        return
    sub = await _invoice_subscription(session, obj)
    if sub is None:
        return
    lines = _get(obj, "lines", "data") or []
    period = _get(lines[0], "period") if lines else None
    start, end = _get(period, "start"), _get(period, "end")
    try:
        intent = await get_stripe().invoice_payment_intent(obj["id"])
    except StripeUnavailable:
        intent = None  # refund() looks it up again
    plan = sub.plan
    payment = Payment(
        kind="dues",
        method="stripe",
        status="pending",
        amount_cents=amount,
        refunded_cents=0,
        user_id=sub.user_id,
        description=(f"Cotisation — {plan.name}" if plan else "Cotisation")[:255],
        plan_id=sub.plan_id,
        stripe_invoice_id=obj["id"],
        stripe_payment_intent_id=intent,
    )
    session.add(payment)
    await session.flush()
    if start and end:
        payment.dues_period = (_ts(start).date(), _ts(end).date() - timedelta(days=1))
    payment.dues_subscription_id = sub.id
    if end:
        # Until Stripe's first `customer.subscription.updated`, the invoice says
        # when the subscription bills next.
        sub.current_period_end = _ts(end)
    if sub.status == "incomplete":
        sub.status = "active"
    paid_at = _ts(_get(obj, "status_transitions", "paid_at")) or utcnow()
    await payments.succeed(session, payment, paid_at)


@payments.on_stripe_event("invoice.payment_failed")
async def _invoice_failed(session: AsyncSession, obj: dict) -> None:
    sub = await _invoice_subscription(session, obj)
    await session.commit()
    # Stripe retries a failed invoice: tell people about its first failure only.
    if sub is None or int(obj.get("attempt_count") or 1) > 1:
        return
    from app.core.expenses import finance_ids

    log.info("A payment of subscription %d failed", sub.id)
    await notify_many(
        session,
        [sub.user_id],
        "Le paiement de votre cotisation a échoué : mettez à jour votre carte",
        link=LINK,
    )
    await notify_many(
        session,
        [i for i in await finance_ids(session) if i != sub.user_id],
        f"Échec du paiement d'un abonnement (abonnement n° {sub.id})",
        link=f"/membership?subscription={sub.id}",
    )


async def _subscription_changed(
    session: AsyncSession, obj: dict, deleted=False
) -> None:
    sub = await _by_stripe_id(session, obj.get("id") or "")
    if sub is None:
        return
    sub.status = "canceled" if deleted else str(obj.get("status") or sub.status)[:32]
    items = _get(obj, "items", "data") or []
    end = (_get(items[0], "current_period_end") if items else None) or obj.get(
        "current_period_end"
    )
    # The Customer Portal and the dashboard schedule a cancellation with
    # `cancel_at` and leave `cancel_at_period_end` false; it ends the subscription
    # then, so that date is its last billing period's end.
    cancel_at = obj.get("cancel_at")
    if cancel_at:
        end = min(end, cancel_at) if end else cancel_at
    sub.cancel_at_period_end = bool(obj.get("cancel_at_period_end") or cancel_at)
    if end:
        sub.current_period_end = _ts(end)
    if sub.status in ENDED and sub.ended_at is None:
        sub.ended_at = utcnow()
    await session.commit()


@payments.on_stripe_event("customer.subscription.updated")
async def _subscription_updated(session: AsyncSession, obj: dict) -> None:
    await _subscription_changed(session, obj)


@payments.on_stripe_event("customer.subscription.deleted")
async def _subscription_deleted(session: AsyncSession, obj: dict) -> None:
    await _subscription_changed(session, obj, deleted=True)


# ---------------------------------------------------------------------------
# Worker: reminders, Stripe clean-up, retention
# ---------------------------------------------------------------------------


async def remind_renewals(
    session: AsyncSession, days: int, today: date | None = None
) -> int:
    """Members whose one-off dues end within `days` and who haven't renewed:
    one notification and one email each."""
    today = today or utcnow().date()
    rows = (
        (
            await session.execute(
                select(Membership).where(
                    Membership.reminded_at.is_(None),
                    Membership.subscription_id.is_(None),
                    Membership.valid_until >= today,
                    Membership.valid_until <= today + timedelta(days=days),
                )
            )
        )
        .scalars()
        .all()
    )
    due = []
    for m in rows:
        m.reminded_at = utcnow()
        if await last_until(session, m.user_id) != m.valid_until:
            continue  # already renewed
        if await live_subscription(session, m.user_id) is not None:
            continue
        due.append((m.user_id, m.valid_until))
    await session.commit()
    for user_id, until in due:
        user = await session.get(User, user_id)
        if user is None:
            continue
        text = f"Votre adhésion se termine le {_fr(until)} : pensez à renouveler votre cotisation"
        await notify_many(session, [user_id], text, link=LINK)
        await send_mail(
            user.mail,
            "Renouvellement de votre cotisation",
            f"Bonjour {user.firstname},\n\n{text}.\n\n{FRONTEND_URL}{LINK}\n",
            purpose="dues_reminder",
        )
    return 0  # once a day


async def delete_stripe_customers(session: AsyncSession) -> int:
    """Delete at Stripe the customers of deleted accounts, which also cancels
    their subscriptions. Returns how many went."""
    rows = (await session.execute(select(StripeCustomerDeletion))).scalars().all()
    done = 0
    for row in rows:
        try:
            await get_stripe().delete_customer(row.customer_id)
        except StripeUnavailable:
            row.attempts += 1
            continue
        await session.delete(row)
        done += 1
    await session.commit()
    if len(rows) > done:
        log.warning("%d Stripe customers still to delete", len(rows) - done)
    return done


async def purge_subscriptions(
    session: AsyncSession, now: datetime | None = None
) -> int:
    """Checkouts never completed, and subscriptions ended 30 days ago. Their
    payments and membership periods stay."""
    now = now or utcnow()
    ids = list(
        (
            await session.execute(
                select(Subscription.id).where(
                    (
                        (Subscription.status == "incomplete")
                        & (Subscription.created_at < now - INCOMPLETE_LIFETIME)
                    )
                    | (Subscription.ended_at < now - ENDED_SUBSCRIPTION_RETENTION)
                )
            )
        ).scalars()
    )
    if ids:
        await session.execute(
            update(Membership)
            .where(Membership.subscription_id.in_(ids))
            .values(subscription_id=None)
        )
        await session.execute(delete(Subscription).where(Subscription.id.in_(ids)))
    await session.commit()
    return len(ids)


def _member_only():
    return ~User.roles.any(Role.name != ROLE_MEMBER)


def _former_members(cutoff: date):
    """(user ID, day their time without a membership started) for accounts holding
    only `member` and no live subscription, where that day is before `cutoff`: the
    end of their last period, or, for those who never had one, their clock's start."""
    last = (
        select(
            Membership.user_id.label("uid"),
            func.max(Membership.valid_until).label("last"),
        )
        .group_by(Membership.user_id)
        .subquery()
    )
    since = func.coalesce(last.c.last, MembershipClock.since)
    return (
        select(User.id, since)
        .outerjoin(last, last.c.uid == User.id)
        .outerjoin(MembershipClock, MembershipClock.user_id == User.id)
        .where(
            since < cutoff,
            _member_only(),
            ~select(Subscription.id)
            .where(Subscription.user_id == User.id, Subscription.status.in_(LIVE))
            .exists(),
        )
    )


async def start_clocks(session: AsyncSession, today: date) -> None:
    """Start the clock of every `member`-only account that never had a membership,
    once the association uses dues (a plan exists); drop the clocks of those who
    paid or hold another role. Without any plan every clock goes: an association
    without dues deletes no one for not paying them."""
    has_membership = select(Membership.id).where(Membership.user_id == User.id).exists()
    if await session.scalar(select(MembershipPlan.id).limit(1)) is None:
        await session.execute(delete(MembershipClock))
        await session.commit()
        return
    await session.execute(
        delete(MembershipClock).where(
            MembershipClock.user_id.in_(
                select(User.id).where(has_membership | ~_member_only())
            )
        )
    )
    new = (
        (
            await session.execute(
                select(User.id).where(
                    _member_only(),
                    ~has_membership,
                    ~select(MembershipClock.user_id)
                    .where(MembershipClock.user_id == User.id)
                    .exists(),
                )
            )
        )
        .scalars()
        .all()
    )
    session.add_all(MembershipClock(user_id=uid, since=today) for uid in new)
    await session.commit()


async def purge_former_members(
    session: AsyncSession, months: int, now: datetime | None = None
) -> int:
    """Warn former members, and members who never paid since dues exist, 30 days
    before their account goes, then delete it."""
    from app.core.erasure import erase_user
    from app.routes.user import _deletable_user_q

    now = now or utcnow()
    today = now.date()
    await start_clocks(session, today)
    keep = timedelta(days=30 * months)
    # A renewal since the warning voids it.
    warned = {
        w.user_id: w
        for w in (await session.execute(select(FormerMemberWarning))).scalars()
    }
    to_warn = dict(
        (
            await session.execute(_former_members(today - keep + FORMER_MEMBER_WARNING))
        ).all()
    )
    for uid, w in list(warned.items()):
        if to_warn.get(uid) != w.last_valid_until:
            await session.delete(w)
            del warned[uid]
    await session.commit()

    erased = 0
    for uid, last in to_warn.items():
        w = warned.get(uid)
        if w is None:
            user = await session.get(User, uid)
            session.add(
                FormerMemberWarning(user_id=uid, last_valid_until=last, warned_at=now)
            )
            await session.commit()
            deletion = max(last + keep, today + FORMER_MEMBER_WARNING)
            paid_once = await last_until(session, uid) is not None
            why = (
                f"votre dernière adhésion ayant pris fin le {_fr(last)}"
                if paid_once
                else f"aucune cotisation n'ayant été payée depuis le {_fr(last)}"
            )
            text = (
                f"Votre compte sera supprimé le {_fr(deletion)}, {why}. "
                "Payez votre cotisation pour le garder"
            )
            await notify_many(session, [uid], text, link=LINK)
            await send_mail(
                user.mail,
                "Suppression prochaine de votre compte",
                f"Bonjour {user.firstname},\n\n{text} : {FRONTEND_URL}{LINK}\n",
                purpose="former_member_warning",
            )
            log.info("Warned former member %d", uid)
        elif last + keep <= today and w.warned_at <= now - FORMER_MEMBER_WARNING:
            user = (
                await session.execute(_deletable_user_q().where(User.id == uid))
            ).scalar_one()
            await erase_user(session, user)
            log.info("Erased former member %d", uid)
            erased += 1
    return erased


@poller("remind_dues", every=timedelta(days=1))
async def _remind_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    return await remind_renewals(session, s.dues_reminder_days)


@poller("delete_stripe_customers", every=timedelta(hours=1))
async def _delete_customers(session: AsyncSession) -> int:
    return await delete_stripe_customers(session)


@poller("purge_dues", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    await purge_subscriptions(session)
    await purge_former_members(session, s.former_member_retention_months)
    return 0  # once a day: erasing accounts isn't a backlog to drain


# ---------------------------------------------------------------------------
# GDPR: export and erasure
# ---------------------------------------------------------------------------


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


@export_section("memberships")
async def _export(session: AsyncSession, user) -> dict:
    periods = (
        await session.execute(
            select(Membership)
            .where(Membership.user_id == user.id)
            .order_by(Membership.valid_from, Membership.id)
        )
    ).scalars()
    subs = (
        await session.execute(
            select(Subscription)
            .where(Subscription.user_id == user.id)
            .order_by(Subscription.created_at, Subscription.id)
        )
    ).scalars()
    customer = await session.get(StripeCustomer, user.id)
    warning = await session.get(FormerMemberWarning, user.id)
    clock = await session.get(MembershipClock, user.id)
    return {
        "periods": [
            {
                "plan": m.plan.name if m.plan else None,
                "valid_from": _iso(m.valid_from),
                "valid_until": _iso(m.valid_until),
                "payment_id": m.payment_id,
                "by_subscription": m.subscription_id is not None,
                "reminded_at": _iso(m.reminded_at),
            }
            for m in periods
        ],
        "subscriptions": [
            {
                "plan": s.plan.name if s.plan else None,
                "status": s.status,
                "current_period_end": _iso(s.current_period_end),
                "cancel_at_period_end": s.cancel_at_period_end,
                "created_at": _iso(s.created_at),
                "ended_at": _iso(s.ended_at),
            }
            for s in subs
        ],
        "stripe_customer": customer.customer_id if customer else None,
        "deletion_warned_at": _iso(warning.warned_at) if warning else None,
        "no_membership_since": _iso(clock.since) if clock else None,
    }


@erasure_step("memberships")
async def _erase(session: AsyncSession, user: User) -> None:
    """Membership periods and subscriptions go (the payments stay, detached, as
    accounting records). The Stripe Customer is queued for deletion at Stripe,
    which cancels its subscriptions: erasure can't wait on Stripe."""
    customer = await session.get(StripeCustomer, user.id)
    if customer is not None:
        session.add(StripeCustomerDeletion(customer_id=customer.customer_id))
        await session.delete(customer)
    for model in (Membership, Subscription, FormerMemberWarning, MembershipClock):
        await session.execute(delete(model).where(model.user_id == user.id))
