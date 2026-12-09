"""Accounting documents (F10): receipts, invoices, tax receipts, credit notes.

A document is a draft until `issue()` numbers it, in the caller's transaction,
from its series (one per type and fiscal year: R2026-0001, F…, D…, A…) and
freezes what it prints into `snapshot`. From then on it is never edited or
deleted, and the API has no route that would do either: a mistake is corrected
by a credit note (`credit()`), which has its own series and never credits more
than what is left of the documents it corrects.

Every payment gets a receipt from `fulfil()`, and every refund a credit note
from `record_refund()`, through the payment hooks: issuing them can't fail a
payment, so a receipt is issued even while the association's identity is
incomplete, and its delivery waits for it. Documents issued by hand (#316)
answer 409 instead, with the missing settings.

After issue, the worker renders the PDF (WeasyPrint, from the templates in
`app/templates/documents/`), stores it once in the admin Nextcloud under
`AssoCORE/Documents/<type>/<fiscal_year>/<number>.pdf`, the legal copy that is
never rendered again, and emails it as an attachment. Each step is retried on
its own: a failure never burns a number.
"""

import asyncio
import base64
import logging
import os
import posixpath
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

import jinja2
from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files, mail, payments
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.finance import current_fiscal_year, fiscal_year_lock, fiscal_year_of
from app.core.notifications import notify_many, notify_role
from app.core.settings import AppSettings, load_settings
from app.core.worker import FAILED, PENDING, PROCESSING, claim, fail, poller, utcnow
from app.db.models import (
    Document,
    DocumentCounter,
    DocumentDelivery,
    DocumentLine,
    DocumentReference,
    Payment,
    User,
)

log = logging.getLogger(__name__)

PREFIXES = {"receipt": "R", "invoice": "F", "tax_receipt": "D", "credit_note": "A"}
TITLES = {
    "receipt": "Reçu",
    "invoice": "Facture",
    "tax_receipt": "Reçu fiscal",
    "credit_note": "Avoir",
}
FOLDER = f"{app_files.ROOT}/Documents"
TEMPLATES = Path(__file__).resolve().parent.parent / "templates" / "documents"
# Where dates on documents are read; timestamps are stored UTC.
TIMEZONE = ZoneInfo(os.getenv("ASSOCIATION_TIMEZONE", "Europe/Paris"))
# Shown on a document's page: what is left of it once credited.
ISSUED = ("issued", "paid", "canceled")
# How often a delivery waiting for the association's identity looks again.
IDENTITY_RETRY = timedelta(minutes=15)

# What a document can't be printed without, per type.
REQUIRED_IDENTITY: dict[str, tuple[str, ...]] = {
    "receipt": ("association_name", "association_address"),
    "credit_note": ("association_name", "association_address"),
    "invoice": ("association_name", "association_address", "invoice_payment_terms"),
    "tax_receipt": (
        "association_name",
        "association_address",
        "tax_receipt_category",
        "tax_receipt_purpose",
        "tax_receipt_signatory_name",
        "tax_receipt_signatory_role",
    ),
}
# Copied into every document at issue.
IDENTITY_KEYS = (
    "association_name",
    "association_address",
    "association_rna",
    "association_siret",
    "legal_vat_mention",
    "invoice_payment_terms",
    "bank_iban",
    "bank_bic",
    "tax_receipt_category",
    "tax_receipt_purpose",
    "tax_receipt_signatory_name",
    "tax_receipt_signatory_role",
)


class IdentityIncomplete(Exception):
    """The association's identity lacks what this document prints (409)."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__("The association's identity is incomplete: " + ", ".join(missing))


class DocumentConflict(Exception):
    """A document in the wrong state for the action (409)."""


def missing_identity(settings: AppSettings, doc_type: str) -> list[str]:
    return [k for k in REQUIRED_IDENTITY[doc_type] if not getattr(settings, k)]


def association_snapshot(settings: AppSettings) -> dict[str, Any]:
    return {k: getattr(settings, k) for k in IDENTITY_KEYS}


# ---------------------------------------------------------------------------
# Numbering and issuing
# ---------------------------------------------------------------------------


async def _locked_counter(
    session: AsyncSession, doc_type: str, fiscal_year: int
) -> DocumentCounter:
    """The series' counter, its row locked until the commit (MariaDB), created
    at the series' first document.

    A missing row is created with INSERT IGNORE before it is locked: a locking
    read of a row that doesn't exist takes an InnoDB gap lock, and two first
    documents of a series would then deadlock on their inserts."""
    where = (DocumentCounter.type == doc_type, DocumentCounter.fiscal_year == fiscal_year)
    if await session.scalar(select(DocumentCounter.last_number).where(*where)) is None:
        await session.execute(
            insert(DocumentCounter)
            .values(type=doc_type, fiscal_year=fiscal_year, last_number=0)
            .prefix_with("IGNORE", dialect="mysql")
            .prefix_with("IGNORE", dialect="mariadb")
            .prefix_with("OR IGNORE", dialect="sqlite")
        )
    stmt = (
        select(DocumentCounter)
        .where(*where)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return await session.scalar(stmt)


def format_number(doc_type: str, fiscal_year: int, n: int) -> str:
    return f"{PREFIXES[doc_type]}{fiscal_year}-{n:04d}"


def _lines_snapshot(doc: Document) -> list[dict]:
    return [
        {
            "label": line.label,
            "quantity": line.quantity,
            "unit_cents": line.unit_cents,
            "total_cents": line.quantity * line.unit_cents,
        }
        for line in doc.lines
    ]


async def issue(
    session: AsyncSession,
    doc: Document,
    *,
    settings: AppSettings | None = None,
    strict: bool = False,
    extra: dict[str, Any] | None = None,
) -> Document:
    """Number and freeze `doc` (a draft with its lines), and queue its delivery.
    No commit. `strict` refuses (IdentityIncomplete) when the association's
    identity lacks what it prints; otherwise its delivery waits for it.
    `extra` goes into the snapshot (what a type prints besides the lines)."""
    if doc.number is not None:
        raise DocumentConflict("This document is already issued")
    s = settings or await load_settings(session)
    missing = missing_identity(s, doc.type)
    if missing and strict:
        raise IdentityIncomplete(missing)
    now = utcnow()
    if doc.fiscal_year is None:
        doc.fiscal_year = fiscal_year_of(now.date(), s.fiscal_year_start_month)
    counter = await _locked_counter(session, doc.type, doc.fiscal_year)
    counter.last_number += 1
    doc.number = format_number(doc.type, doc.fiscal_year, counter.last_number)
    doc.status = "issued"
    doc.issued_at = now
    doc.total_cents = sum(line.quantity * line.unit_cents for line in doc.lines)
    doc.snapshot = {
        "recipient": {
            "name": doc.recipient_name,
            "address": doc.recipient_address,
            "siret": doc.recipient_siret,
        },
        "lines": _lines_snapshot(doc),
        # Copied once complete: until then the delivery waits, and nothing printed.
        "association": None if missing else association_snapshot(s),
        **(extra or {}),
    }
    session.add(doc)
    await session.flush()
    session.add(DocumentDelivery(document_id=doc.id, send=True))
    log.info("Issued document %d", doc.id)
    return doc


async def credited_cents(session: AsyncSession, document_id: int) -> int:
    """How much of a document its credit notes have corrected so far. A locking
    read: under REPEATABLE READ a plain one would read the transaction's
    snapshot and miss a credit note committed since."""
    totals = await session.scalars(
        select(Document.total_cents)
        .join(DocumentReference, DocumentReference.credit_note_id == Document.id)
        .where(DocumentReference.document_id == document_id)
        .with_for_update()
    )
    return -sum(totals)


async def credit(
    session: AsyncSession,
    documents: list[Document],
    amount_cents: int,
    label: str,
    *,
    created_by: int | None = None,
) -> Document | None:
    """Issue a credit note for `amount_cents` correcting `documents` (the first
    one names the recipient), capped at what is left uncredited of each. No
    commit. Returns None when nothing is left to credit."""
    if not documents or amount_cents <= 0:
        return None
    s = await load_settings(session)
    fiscal_year = fiscal_year_of(utcnow().date(), s.fiscal_year_start_month)
    # The corrected documents locked: two credits of the same document run one
    # after the other, and the second reads what the first credited.
    await session.execute(
        select(Document.id)
        .where(Document.id.in_([d.id for d in documents]))
        .with_for_update()
    )
    for doc in documents:
        left = doc.total_cents - await credited_cents(session, doc.id)
        amount_cents = min(amount_cents, left)
    if amount_cents <= 0:
        return None
    first = documents[0]
    note = Document(
        type="credit_note",
        fiscal_year=fiscal_year,
        recipient_user_id=first.recipient_user_id,
        recipient_name=first.recipient_name,
        recipient_address=first.recipient_address,
        recipient_email=first.recipient_email,
        recipient_siret=first.recipient_siret,
        payment_id=first.payment_id,
        created_by=created_by,
        lines=[DocumentLine(position=1, label=label[:255], quantity=1, unit_cents=-amount_cents)],
    )
    await issue(
        session,
        note,
        settings=s,
        extra={
            "references": [
                {
                    "type": d.type,
                    "number": d.number,
                    "issued_at": d.issued_at.isoformat() if d.issued_at else None,
                }
                for d in documents
            ]
        },
    )
    for doc in documents:
        session.add(DocumentReference(credit_note_id=note.id, document_id=doc.id))
    return note


# ---------------------------------------------------------------------------
# Receipts and credit notes from payments (F11)
# ---------------------------------------------------------------------------


async def payer_of(session: AsyncSession, payment: Payment) -> tuple[str, str | None]:
    """The payer's name, and their email when they have no account."""
    if payment.user_id is not None:
        user = await session.get(User, payment.user_id)
        if user is not None:
            return f"{user.firstname} {user.name}"[:255], None
    return (payment.payer_name or "Anonyme")[:255], payment.payer_email


async def payment_documents(session: AsyncSession, payment_id: int) -> list[Document]:
    """The documents acknowledging a payment: its receipt, then its tax receipt."""
    return list(
        (
            await session.execute(
                select(Document)
                .where(
                    Document.payment_id == payment_id,
                    Document.type.in_(("receipt", "tax_receipt")),
                    Document.number.is_not(None),
                )
                .order_by(Document.id)
            )
        ).scalars()
    )


@payments.on_fulfil
async def issue_receipt(session: AsyncSession, payment: Payment) -> Document | None:
    """The receipt of a payment just fulfilled, numbered in its fiscal year."""
    if await session.scalar(
        select(Document.id).where(
            Document.payment_id == payment.id, Document.type == "receipt"
        )
    ):
        return None
    name, email = await payer_of(session, payment)
    receipt = Document(
        type="receipt",
        fiscal_year=payment.fiscal_year,
        recipient_user_id=payment.user_id,
        recipient_name=name,
        recipient_email=email,
        payment_id=payment.id,
        paid_at=payment.paid_at,
        created_by=payment.recorded_by,
        lines=[
            DocumentLine(
                position=1,
                label=payment.description,
                quantity=1,
                unit_cents=payment.amount_cents,
            )
        ],
    )
    return await issue(
        session,
        receipt,
        extra={
            "payment": {
                "method": payment.method,
                "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
            }
        },
    )


@payments.on_refund
async def credit_refund(session: AsyncSession, payment: Payment, amount: int) -> None:
    docs = await payment_documents(session, payment.id)
    if not docs:
        return  # paid before documents existed
    full = payment.refunded_cents >= payment.amount_cents
    label = ("Remboursement" if full else "Remboursement partiel") + (
        " — " + ", ".join(d.number for d in docs)
    )
    await credit(session, docs, amount, label)


# ---------------------------------------------------------------------------
# The fiscal year's start month is locked once documents exist
# ---------------------------------------------------------------------------


@fiscal_year_lock
async def _documents_issued_in(session: AsyncSession, year: int) -> bool:
    return (
        await session.scalar(
            select(Document.id)
            .where(Document.fiscal_year == year, Document.number.is_not(None))
            .limit(1)
        )
        is not None
    )


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def euros(cents: int) -> str:
    """1234567 → "12 345,67 €", as French documents print it."""
    sign = "-" if cents < 0 else ""
    units, rest = divmod(abs(cents), 100)
    return f"{sign}{units:,}".replace(",", " ") + f",{rest:02d} €"


def _date(value: str | datetime | date | None) -> str:
    """Timestamps are stored naive UTC: printed in the association's timezone,
    so a payment at 00:30 on 1 January isn't dated 31 December."""
    if value is None:
        return ""
    if isinstance(value, str):
        value = date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(value)
    if isinstance(value, datetime):
        value = value.replace(tzinfo=value.tzinfo or UTC).astimezone(TIMEZONE)
    return value.strftime("%d/%m/%Y")


_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(TEMPLATES),
    autoescape=True,
    undefined=jinja2.StrictUndefined,
)
_env.filters["euros"] = euros
_env.filters["date"] = _date


def render_html(
    doc: Document, logo: str | None = None, signature: str | None = None
) -> str:
    """The document's HTML, from its snapshot only (and the images, as data URIs)."""
    return _env.get_template(f"{doc.type}.html").render(
        doc=doc,
        title=TITLES[doc.type],
        s=doc.snapshot,
        a=doc.snapshot["association"],
        logo=logo,
        signature=signature,
    )


def html_to_pdf(html: str) -> bytes:
    """WeasyPrint, imported here: its native libraries (pango) are only needed
    by the worker, and a bare dev machine may lack them. Tests replace this."""
    from weasyprint import HTML

    return HTML(string=html, base_url=str(TEMPLATES), url_fetcher=_fetcher()).write_pdf()


def allowed_url(url: str) -> bool:
    """Only the templates' own files (the font) and data: URIs (the logo): a
    template printing raw HTML by mistake still can't reach anything else."""
    if url.startswith("data:"):
        return True
    parsed = urlparse(url)
    if parsed.scheme != "file":
        return False
    return Path(unquote(parsed.path)).resolve().is_relative_to(TEMPLATES.resolve())


def _fetcher():
    from weasyprint.urls import URLFetcher

    class OwnFiles(URLFetcher):
        def fetch(self, url, headers=None):
            if not allowed_url(url):
                raise ValueError("Documents load only their own files")
            return super().fetch(url, headers)

    return OwnFiles(allowed_protocols={"file", "data"})


async def _image(path: str | None) -> str | None:
    if not path:
        return None
    data = await app_files.get(path)
    kind = "jpeg" if path.endswith(".jpg") else "png"
    return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"


async def render_pdf(session: AsyncSession, doc: Document) -> bytes:
    s = await load_settings(session)
    signature = (
        await _image(s.tax_receipt_signature_path)
        if doc.type == "tax_receipt"
        else None
    )
    html = render_html(doc, await _image(s.association_logo_path), signature)
    # In a thread: laying out a page takes a few hundred milliseconds.
    return await asyncio.to_thread(html_to_pdf, html)


def pdf_path(doc: Document) -> str:
    return posixpath.join(FOLDER, doc.type, str(doc.fiscal_year), f"{doc.number}.pdf")


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------


def queue_delivery(
    session: AsyncSession, doc: Document, row: DocumentDelivery | None
) -> bool:
    """Queue (again) rendering and sending `doc`. No commit. `row` is its
    delivery, locked. False while the worker holds it (its lease running):
    resetting it then would mail the PDF twice, or be lost when the worker
    deletes the row."""
    if row is None:
        session.add(DocumentDelivery(document_id=doc.id, send=True))
        return True
    if row.status == PROCESSING and row.locked_until and row.locked_until > utcnow():
        return False
    row.send, row.status, row.run_at = True, PENDING, utcnow()
    row.attempts, row.locked_until, row.last_error = 0, None, None
    return True


async def recipient_address(session: AsyncSession, doc: Document) -> str | None:
    if doc.recipient_email:
        return doc.recipient_email
    if doc.recipient_user_id is not None:
        user = await session.get(User, doc.recipient_user_id)
        return user.mail if user is not None else None
    return None


def _mail_text(doc: Document) -> tuple[str, str]:
    a = doc.snapshot["association"]
    title = TITLES[doc.type]
    subject = f"{title} n° {doc.number} — {a['association_name']}"
    body = (
        f"Bonjour,\n\n"
        f"Veuillez trouver ci-joint le document {title.lower()} n° {doc.number}.\n"
    )
    if doc.type == "credit_note":
        refs = ", ".join(r["number"] for r in doc.snapshot.get("references", []))
        body += f"Cet avoir corrige le document {refs}.\n"
        if any(r["type"] == "tax_receipt" for r in doc.snapshot.get("references", [])):
            body += "Le reçu fiscal qu'il corrige ne peut plus être utilisé pour la réduction d'impôt.\n"
    body += f"\nCordialement,\n{a['association_name']}\n"
    return subject, body


async def _wait_for_identity(
    session: AsyncSession, row: DocumentDelivery, doc: Document
) -> bool:
    """Copy the association's identity into a document issued without it.
    Returns False, rescheduling the row, while it is still incomplete."""
    s = await load_settings(session)
    missing = missing_identity(s, doc.type)
    if not missing:
        doc.snapshot = {**doc.snapshot, "association": association_snapshot(s)}
        await session.commit()
        return True
    # Admins hear of it once, whatever the number of documents waiting.
    first = row.waiting_since is None and (
        await session.scalar(
            select(DocumentDelivery.id)
            .where(DocumentDelivery.waiting_since.is_not(None), DocumentDelivery.id != row.id)
            .limit(1)
        )
    ) is None
    now = utcnow()
    row.waiting_since = row.waiting_since or now
    # Waiting isn't failing: give the attempt back.
    row.status, row.locked_until, row.run_at = PENDING, None, now + IDENTITY_RETRY
    row.attempts = max(row.attempts - 1, 0)
    await session.commit()
    if first:
        await notify_role(
            session,
            "admin",
            "Des documents attendent l'identité de l'association (paramètres) : "
            + ", ".join(missing),
        )
    return False


async def _deliver(session: AsyncSession, row: DocumentDelivery, doc: Document) -> None:
    if doc.snapshot.get("association") is None:
        if not await _wait_for_identity(session, row, doc):
            return
    data = None
    if doc.pdf_path is None:
        data = await render_pdf(session, doc)
        path = pdf_path(doc)
        await app_files.put(path, data)
        doc.pdf_path = path
        await session.commit()
    if row.send and mail.MAIL_ENABLED:
        to = await recipient_address(session, doc)
        if to:
            if data is None:
                data = await app_files.get(doc.pdf_path)
            subject, body = _mail_text(doc)
            sent = await mail.send_mail(
                to,
                subject,
                body,
                purpose="document",
                attachments=[mail.Attachment(f"{doc.number}.pdf", data, "application/pdf")],
            )
            if not sent:
                raise RuntimeError("the mail relay refused the document")
            doc.sent_at = utcnow()
    await session.delete(row)
    await session.commit()
    log.info("Delivered document %d", doc.id)


async def deliver_pending(session: AsyncSession) -> int:
    rows = await claim(session, DocumentDelivery, batch=10)
    for row_id, doc_id in [(r.id, r.document_id) for r in rows]:
        row = await session.get(DocumentDelivery, row_id)
        doc = await session.get(Document, doc_id)
        if row is None or doc is None:
            continue
        try:
            await _deliver(session, row, doc)
        except Exception as e:
            log.warning("Delivering document %d failed", doc_id, exc_info=True)
            # The rollback expires everything loaded: read the row again.
            await session.rollback()
            row = await session.get(DocumentDelivery, row_id)
            if row is None:
                continue
            await fail(session, row, e, base_delay=timedelta(minutes=1))
            if row.status == FAILED:
                # Given up: finance hears of it, and "resend" queues it again.
                await session.delete(row)
                await session.commit()
                await _tell_finance(session, doc_id)
    return len(rows)


async def _tell_finance(session: AsyncSession, doc_id: int) -> None:
    from app.core.expenses import finance_ids

    doc = await session.get(Document, doc_id)
    if doc is not None:
        await notify_many(
            session,
            await finance_ids(session),
            f"Document {doc.number} : génération ou envoi impossible",
            link=f"/documents/{doc_id}",
        )


@poller("deliver_documents")
async def _deliver_documents(session: AsyncSession) -> int:
    return await deliver_pending(session)


# ---------------------------------------------------------------------------
# Retention: accounting records, kept `accounting_retention_years`
# ---------------------------------------------------------------------------


async def _delete_documents(session: AsyncSession, ids: Iterable[int]) -> None:
    # Explicit: SQLite, in tests, ignores ON DELETE.
    ids = list(ids)
    await session.execute(
        delete(DocumentReference).where(
            or_(
                DocumentReference.credit_note_id.in_(ids),
                DocumentReference.document_id.in_(ids),
            )
        )
    )
    await session.execute(delete(DocumentLine).where(DocumentLine.document_id.in_(ids)))
    await session.execute(
        delete(DocumentDelivery).where(DocumentDelivery.document_id.in_(ids))
    )
    await session.execute(delete(Document).where(Document.id.in_(ids)))


async def purge_documents(
    session: AsyncSession, years: int, current_year: int, batch: int = 500
) -> int:
    """Issued documents, with their PDFs and series, whose fiscal year ended
    more than `years` years ago."""
    cutoff = current_year - years
    rows = (
        await session.execute(
            select(Document.id, Document.pdf_path)
            .where(Document.fiscal_year < cutoff, Document.number.is_not(None))
            .limit(batch)
        )
    ).all()
    if rows:
        await _delete_documents(session, [r.id for r in rows])
    await session.execute(
        delete(DocumentCounter).where(DocumentCounter.fiscal_year < cutoff)
    )
    await session.commit()
    for _, path in rows:
        if path:
            try:
                await app_files.remove(path)
            except Exception:
                log.warning("Could not remove a purged document's PDF", exc_info=True)
    return len(rows)


@poller("purge_documents", every=timedelta(days=1))
async def _purge_documents(session: AsyncSession) -> int:
    s = await load_settings(session)
    return await purge_documents(
        session, s.accounting_retention_years, await current_fiscal_year(session)
    )


# ---------------------------------------------------------------------------
# GDPR: export and erasure
# ---------------------------------------------------------------------------


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


@export_section("documents")
async def _export_documents(session: AsyncSession, user) -> list[dict]:
    """The documents addressed to the user. The PDFs are downloadable from the app."""
    docs = (
        await session.execute(
            select(Document)
            .where(Document.recipient_user_id == user.id, Document.number.is_not(None))
            .order_by(Document.id)
        )
    ).scalars()
    return [
        {
            "type": d.type,
            "number": d.number,
            "fiscal_year": d.fiscal_year,
            "status": d.status,
            "recipient_name": d.recipient_name,
            "recipient_address": d.recipient_address,
            "total_cents": d.total_cents,
            "issued_at": _iso(d.issued_at),
            "paid_at": _iso(d.paid_at),
            "sent_at": _iso(d.sent_at),
            "lines": [
                {"label": ln.label, "quantity": ln.quantity, "unit_cents": ln.unit_cents}
                for ln in d.lines
            ],
        }
        for d in docs
    ]


@erasure_step("documents")
async def _erase_documents(session: AsyncSession, user: User) -> None:
    """Issued documents are accounting records: they stay, detached from the
    account, with the name they were issued to, until their retention ends."""
    await session.execute(
        update(Document)
        .where(Document.recipient_user_id == user.id)
        .values(recipient_user_id=None)
    )
    await session.execute(
        update(Document).where(Document.created_by == user.id).values(created_by=None)
    )
