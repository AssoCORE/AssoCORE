"""Donations (F11, #307): public, no account needed.

`POST /public/donation/checkout` opens a Checkout for a free amount within the
global bounds. The donor leaves a name, an email and optionally a message; a
donation is never linked to an account by matching emails. Once paid, the donor
gets a thank-you email and the treasurers a notification. Treasurers also record
donations by hand (`POST /payment/manual`), which send neither.

A donor asks for a tax receipt (reçu fiscal, CERFA 11580) with their address,
when the association offers them: `core/tax_receipts.py` (F10).
"""

import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import payments
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.mail import send_mail
from app.core.notifications import notify_many
from app.core.worker import poller, utcnow
from app.db.models import DonationMessage, DonationTaxRequest, Payment, User

log = logging.getLogger(__name__)


def euros(cents: int) -> str:
    return f"{cents // 100},{cents % 100:02d} €"


async def start_checkout(
    session: AsyncSession,
    amount_cents: int,
    name: str,
    email: str,
    message: str | None,
    tax_address: str | None = None,
    is_company: bool = False,
) -> str:
    """A pending donation and its Checkout URL. `tax_address` asks for a tax
    receipt (F10), once paid. Raises PaymentError (amount, or a tax receipt
    the association doesn't offer) or StripeUnavailable."""
    amount = payments.check_free_amount(amount_cents)
    if tax_address is not None:
        from app.core import tax_receipts
        from app.core.settings import load_settings

        if not tax_receipts.offered(await load_settings(session)):
            raise payments.PaymentError("The association doesn't issue tax receipts")
    payment = Payment(
        kind="donation",
        method="stripe",
        status="pending",
        amount_cents=amount,
        refunded_cents=0,
        payer_name=name,
        payer_email=email,
        description="Don",
    )
    session.add(payment)
    await session.flush()
    if message:
        session.add(DonationMessage(payment_id=payment.id, message=message))
    if tax_address is not None:
        session.add(
            DonationTaxRequest(
                payment_id=payment.id, address=tax_address, is_company=is_company
            )
        )
    return await payments.start_checkout(
        session,
        payment,
        success_path="/don?merci=1",
        cancel_path="/don",
        customer_email=email,
    )


async def _manual(session: AsyncSession, t: payments.ManualTarget) -> payments.Prepared:
    if t.user_id is None and not t.payer_name:
        raise payments.PaymentError("A donation needs a member or the donor's name")
    return payments.Prepared(description="Don")


async def _after(session: AsyncSession, payment: Payment) -> None:
    """A card donation: thank the donor, tell the treasurers."""
    if payment.method != "stripe":
        return
    from app.core.expenses import finance_ids

    if payment.payer_email:
        await send_mail(
            payment.payer_email,
            "Merci pour votre don",
            f"Bonjour {payment.payer_name or ''},\n\n"
            f"Nous avons bien reçu votre don de {euros(payment.amount_cents)}. "
            "Merci pour votre soutien.\n",
            purpose="donation_thanks",
        )
    await notify_many(
        session,
        await finance_ids(session),
        f"Nouveau don : {euros(payment.amount_cents)} (paiement n° {payment.id})",
        link="/payments",
    )


payments.payment_kind("donation", after=_after, manual=_manual)


async def message_of(session: AsyncSession, payment_id: int) -> str | None:
    row = await session.get(DonationMessage, payment_id)
    return row.message if row else None


async def purge_messages(session: AsyncSession, months: int, now=None) -> int:
    """Messages past their retention, and those whose payment is gone."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    result = await session.execute(
        delete(DonationMessage).where(
            (DonationMessage.created_at < cutoff)
            | DonationMessage.payment_id.not_in(select(Payment.id))
        )
    )
    await session.commit()
    return result.rowcount or 0


@poller("purge_donation_messages", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    return await purge_messages(session, s.donation_message_retention_months)


@export_section("donation_messages")
async def _export(session: AsyncSession, user) -> list[dict]:
    rows = (
        await session.execute(
            select(DonationMessage)
            .join(Payment, Payment.id == DonationMessage.payment_id)
            .where(Payment.user_id == user.id)
        )
    ).scalars()
    return [
        {
            "payment_id": m.payment_id,
            "message": m.message,
            "at": m.created_at.isoformat(),
        }
        for m in rows
    ]


@erasure_step("donation_messages")
async def _erase(session: AsyncSession, user: User) -> None:
    await session.execute(
        delete(DonationMessage).where(
            DonationMessage.payment_id.in_(
                select(Payment.id).where(Payment.user_id == user.id)
            )
        )
    )
