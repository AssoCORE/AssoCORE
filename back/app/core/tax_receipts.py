"""Tax receipts for donations (F10, #316): reçus fiscaux, CERFA 11580.

Off by default (`tax_receipts_enabled`): an association that isn't of general
interest or public utility is fined for issuing them. When on, the public
donation form asks for a postal address and whether the donor wants one; a
donation paid with that request gets one tax receipt, issued by `fulfil()` next
to its plain receipt. The address waits in `donation_tax_requests` only until
then. Treasurers issue one by hand for a donation recorded by hand.

A refunded donation's credit note references both its receipts, and tells the
donor the tax receipt no longer applies (`core/documents.py`).
"""

import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import documents, payments
from app.core.settings import AppSettings, load_settings
from app.core.worker import poller, utcnow
from app.db.models import Document, DocumentLine, DonationTaxRequest, Payment

log = logging.getLogger(__name__)

METHODS = {
    "stripe": "Carte bancaire",
    "cash": "Remise d'espèces",
    "cheque": "Chèque",
    "transfer": "Virement",
}


class TaxReceiptRefused(Exception):
    """This donation can't get a tax receipt (409)."""


def amount_in_words(cents: int) -> str:
    """1234,50 € → "mille deux cent trente-quatre euros et cinquante centimes"."""
    from num2words import num2words

    units, rest = divmod(cents, 100)
    words = f"{num2words(units, lang='fr')} euro{'s' if units > 1 else ''}"
    if rest:
        words += f" et {num2words(rest, lang='fr')} centime{'s' if rest > 1 else ''}"
    return words


async def _issue(
    session: AsyncSession,
    payment: Payment,
    address: str,
    is_company: bool,
    settings: AppSettings,
    *,
    strict: bool,
    by: int | None = None,
) -> Document:
    name, email = await documents.payer_of(session, payment)
    doc = Document(
        type="tax_receipt",
        fiscal_year=payment.fiscal_year,
        recipient_user_id=payment.user_id,
        recipient_name=name,
        recipient_address=address,
        recipient_email=email,
        payment_id=payment.id,
        paid_at=payment.paid_at,
        created_by=by,
        lines=[
            DocumentLine(
                position=1, label="Don", quantity=1, unit_cents=payment.amount_cents
            )
        ],
    )
    return await documents.issue(
        session,
        doc,
        settings=settings,
        strict=strict,
        extra={
            "donation": {
                "amount_words": amount_in_words(payment.amount_cents),
                "date": payment.paid_at.isoformat() if payment.paid_at else None,
                "method": METHODS[payment.method],
                "form": "Déclaration de don manuel",
                "nature": "Numéraire",
                "article": "238 bis" if is_company else "200",
                "is_company": is_company,
            }
        },
    )


async def has_tax_receipt(session: AsyncSession, payment_id: int) -> bool:
    return (
        await session.scalar(
            select(Document.id).where(
                Document.payment_id == payment_id, Document.type == "tax_receipt"
            )
        )
        is not None
    )


@payments.on_fulfil
async def _on_donation(session: AsyncSession, payment: Payment) -> None:
    """A donation paid with a request for a tax receipt gets one. The address
    goes into it, and its request row goes."""
    if payment.kind != "donation":
        return
    request = await session.get(DonationTaxRequest, payment.id)
    if request is None:
        return
    s = await load_settings(session)
    if s.tax_receipts_enabled and not await has_tax_receipt(session, payment.id):
        # Not strict: a payment can't fail for it, the delivery waits instead.
        await _issue(session, payment, request.address, request.is_company, s, strict=False)
    await session.delete(request)


async def issue_for(
    session: AsyncSession, payment: Payment, address: str, is_company: bool, by: int
) -> Document:
    """A tax receipt for a recorded donation, issued by a treasurer. No commit.
    Raises TaxReceiptRefused or IdentityIncomplete."""
    s = await load_settings(session)
    if not s.tax_receipts_enabled:
        raise TaxReceiptRefused("Tax receipts are turned off in the settings")
    if payment.kind != "donation" or payment.status not in ("succeeded", "partially_refunded"):
        raise TaxReceiptRefused("Only a paid donation gets a tax receipt")
    if payment.refunded_cents:
        raise TaxReceiptRefused("A donation partly refunded gets no tax receipt")
    if await has_tax_receipt(session, payment.id):
        raise TaxReceiptRefused("This donation already has a tax receipt")
    doc = await _issue(session, payment, address, is_company, s, strict=True, by=by)
    await session.execute(
        delete(DonationTaxRequest).where(DonationTaxRequest.payment_id == payment.id)
    )
    log.info("User %d issued a tax receipt for payment %d", by, payment.id)
    return doc


def offered(settings: AppSettings) -> bool:
    """Whether the donation form offers a tax receipt: on, and printable."""
    return settings.tax_receipts_enabled and not documents.missing_identity(
        settings, "tax_receipt"
    )


async def purge_requests(session: AsyncSession, days: int, now=None) -> int:
    """Addresses of donations never paid: gone with the attempt (the payment's
    own retention), or their payment already gone."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    result = await session.execute(
        delete(DonationTaxRequest).where(
            (DonationTaxRequest.created_at < cutoff)
            | DonationTaxRequest.payment_id.not_in(select(Payment.id))
        )
    )
    await session.commit()
    return result.rowcount or 0


@poller("purge_donation_tax_requests", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    s = await load_settings(session)
    return await purge_requests(session, s.payment_attempt_retention_days)
