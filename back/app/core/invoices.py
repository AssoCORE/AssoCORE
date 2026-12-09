"""Invoices to third parties (F10, #316): sponsors, partners, clients.

A treasurer drafts an invoice (editable lines, due date, a billing contact or
typed-in details), then issues it: numbered, frozen and emailed like every
document, and refused (409) while the association's identity lacks what an
invoice prints. An issued invoice becomes `paid` when its money arrives, through
"mark paid" (a manual `invoice` payment) or a public payment link (an F11
payment request for its amount), or `canceled`, which issues a credit note for
its full amount: the invoice keeps its number. A draft is simply deleted.

Overdue is computed on read: issued, and past its due date.
"""

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import documents, payment_requests, payments, refunds
from app.core.worker import poller, utcnow
from app.db.models import (
    BillingContact,
    Document,
    DocumentDelivery,
    DocumentLine,
    Payment,
    PaymentRequest,
)

log = logging.getLogger(__name__)


def is_overdue(doc: Document, today: date | None = None) -> bool:
    return (
        doc.type == "invoice"
        and doc.status == "issued"
        and doc.due_at is not None
        and doc.due_at < (today or date.today())
    )


def set_lines(doc: Document, lines: list[tuple[str, int, int]]) -> None:
    """Replace a draft's lines with (label, quantity, unit_cents)."""
    doc.lines = [
        DocumentLine(position=i, label=label, quantity=quantity, unit_cents=unit)
        for i, (label, quantity, unit) in enumerate(lines, start=1)
    ]
    doc.total_cents = sum(q * u for _, q, u in lines)


def copy_contact(doc: Document, contact: BillingContact) -> None:
    doc.contact_id = contact.id
    doc.recipient_name = contact.name
    doc.recipient_address = contact.address
    doc.recipient_email = contact.email
    doc.recipient_siret = contact.siret


def _check_draft(doc: Document) -> None:
    if doc.type != "invoice" or doc.status != "draft":
        raise documents.DocumentConflict("Only an invoice draft can be changed")


async def issue_invoice(session: AsyncSession, doc: Document, by: int) -> Document:
    """Number and freeze a draft. No commit. Raises IdentityIncomplete or
    DocumentConflict."""
    _check_draft(doc)
    if not doc.lines or doc.total_cents <= 0:
        raise documents.DocumentConflict("An invoice needs lines and a positive total")
    if not doc.recipient_address:
        raise documents.DocumentConflict("An invoice needs the recipient's address")
    if doc.due_at is None:
        # Code de commerce L441-9: an invoice states when payment is due.
        raise documents.DocumentConflict("An invoice needs its due date (due_at)")
    contact = await session.get(BillingContact, doc.contact_id) if doc.contact_id else None
    await documents.issue(
        session,
        doc,
        strict=True,
        extra={
            "due_at": doc.due_at.isoformat() if doc.due_at else None,
            "vat_number": contact.vat_number if contact else None,
        },
    )
    if contact is not None:
        contact.last_invoiced_at = doc.issued_at
    log.info("User %d issued invoice %d", by, doc.id)
    return doc


def _check_unpaid(doc: Document, action: str) -> None:
    if doc.type != "invoice" or doc.status != "issued":
        raise documents.DocumentConflict(f"Only an issued, unpaid invoice can be {action}")


async def _close_link(session: AsyncSession, doc: Document) -> None:
    if doc.request_id is None:
        return
    r = await session.get(PaymentRequest, doc.request_id)
    if r is not None and r.active:
        r.active, r.closed_at = False, utcnow()


async def mark_paid(
    session: AsyncSession, doc: Document, method: str, paid_at: datetime, by: int
) -> Payment:
    """Record the invoice's money, received by hand (a transfer, a cheque…):
    a manual `invoice` payment, which marks it paid. Commits."""
    _check_unpaid(doc, "marked paid")
    payment = Payment(
        kind="invoice",
        method=method,
        status="pending",
        amount_cents=doc.total_cents,
        refunded_cents=0,
        payer_name=doc.recipient_name[:255],
        payer_email=doc.recipient_email,
        description=f"Facture {doc.number}"[:255],
        recorded_by=by,
    )
    session.add(payment)
    await session.flush()
    doc.payment_id = payment.id
    await payments.succeed(session, payment, paid_at)
    log.info("User %d marked invoice %d paid", by, doc.id)
    return payment


async def payment_link(session: AsyncSession, doc: Document, by: int) -> PaymentRequest:
    """A public payment request for the invoice's amount, made once. No commit."""
    _check_unpaid(doc, "paid by link")
    if doc.request_id is not None:
        r = await session.get(PaymentRequest, doc.request_id)
        if r is not None:
            if not r.active:
                r.active, r.closed_at = True, None
            return r
    r = PaymentRequest(
        created_by=by,
        title=f"Facture {doc.number}",
        description=f"Règlement de la facture {doc.number}",
        amount_cents=doc.total_cents,
        audience="public",
        public_token=payment_requests.new_token(),
        active=True,
        max_payments=1,
    )
    session.add(r)
    await session.flush()
    doc.request_id = r.id
    return r


async def cancel(session: AsyncSession, doc: Document, by: int) -> Document:
    """Cancel an issued, unpaid invoice with a credit note for its full amount.
    No commit. Returns the credit note."""
    _check_unpaid(doc, "canceled")
    note = await documents.credit(
        session, [doc], doc.total_cents, f"Annulation de la facture {doc.number}", created_by=by
    )
    doc.status = "canceled"
    await _close_link(session, doc)
    log.info("User %d canceled invoice %d", by, doc.id)
    return note


# ---------------------------------------------------------------------------
# Payments: the `invoice` kind, and payment links
# ---------------------------------------------------------------------------


async def _invoice_of(session: AsyncSession, payment: Payment) -> Document | None:
    if payment.kind == "invoice":
        where = Document.payment_id == payment.id
    elif payment.kind == "request" and payment.request_id is not None:
        where = Document.request_id == payment.request_id
    else:
        return None
    return await session.scalar(
        select(Document).where(Document.type == "invoice", where)
    )


@payments.on_fulfil
async def _paid(session: AsyncSession, payment: Payment) -> None:
    doc = await _invoice_of(session, payment)
    if doc is None or doc.payment_id == payment.id and doc.status == "paid":
        return
    if payment.kind == "request" and await refunds.is_queued(session, payment.id):
        return  # paid twice through the link: this one goes back
    if doc.status != "issued":
        # A checkout started before the invoice was marked paid or canceled:
        # the money goes back instead of being kept silently.
        if payment.kind == "request" and refunds.queue(session, payment):
            log.info("Invoice %d already %s: payment %d refunded", doc.id, doc.status, payment.id)
        else:
            log.warning("Invoice %d already %s, payment %d kept", doc.id, doc.status, payment.id)
        return
    doc.status, doc.paid_at, doc.payment_id = "paid", payment.paid_at, payment.id
    await _close_link(session, doc)
    log.info("Invoice %d paid by payment %d", doc.id, payment.id)


@payments.on_refund
async def _refunded(session: AsyncSession, payment: Payment, amount: int) -> None:
    """A fully refunded payment no longer pays its invoice."""
    if payment.status != "refunded":
        return
    doc = await _invoice_of(session, payment)
    if doc is not None and doc.status == "paid" and doc.payment_id == payment.id:
        doc.status, doc.paid_at = "issued", None


async def _manual_invoice(
    session: AsyncSession, t: payments.ManualTarget
) -> payments.Prepared:
    if not t.payer_name:
        raise payments.PaymentError("An invoice payment needs the payer's name")
    return payments.Prepared(description=f"Facture — {t.payer_name}")


# Any money from a third party is an `invoice` payment, so the budget's income
# and the payments never disagree. "Mark paid" links one to its invoice; one
# recorded on its own (a sponsor's transfer without an invoice) stays unlinked.
payments.payment_kind("invoice", manual=_manual_invoice)


# ---------------------------------------------------------------------------
# Retention: drafts never issued, contacts no longer invoiced
# ---------------------------------------------------------------------------


async def purge_drafts(session: AsyncSession, months: int, now=None) -> int:
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    ids = list(
        (
            await session.execute(
                select(Document.id).where(
                    Document.status == "draft",
                    func.coalesce(Document.updated_at, Document.created_at) < cutoff,
                )
            )
        ).scalars()
    )
    if ids:
        await session.execute(delete(DocumentLine).where(DocumentLine.document_id.in_(ids)))
        await session.execute(
            delete(DocumentDelivery).where(DocumentDelivery.document_id.in_(ids))
        )
        await session.execute(delete(Document).where(Document.id.in_(ids)))
    await session.commit()
    return len(ids)


async def purge_contacts(session: AsyncSession, months: int, now=None) -> int:
    """Contacts last invoiced (or created, if never) `months` ago. Their issued
    invoices keep the details they were issued with."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    ids = list(
        (
            await session.execute(
                select(BillingContact.id).where(
                    BillingContact.created_at < cutoff,
                    (BillingContact.last_invoiced_at.is_(None))
                    | (BillingContact.last_invoiced_at < cutoff),
                    # A draft still uses it.
                    BillingContact.id.not_in(
                        select(Document.contact_id).where(
                            Document.status == "draft", Document.contact_id.is_not(None)
                        )
                    ),
                )
            )
        ).scalars()
    )
    if ids:
        await detach_contacts(session, ids)
        await session.execute(delete(BillingContact).where(BillingContact.id.in_(ids)))
    await session.commit()
    return len(ids)


async def detach_contacts(session: AsyncSession, ids: list[int]) -> None:
    await session.execute(
        update(Document).where(Document.contact_id.in_(ids)).values(contact_id=None)
    )


@poller("purge_invoice_drafts_and_contacts", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    return await purge_drafts(session, s.invoice_draft_retention_months) + (
        await purge_contacts(session, s.billing_contact_retention_months)
    )
