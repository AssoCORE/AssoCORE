"""Third-party invoices and tax receipts issued by hand (F10, #316), all for
treasurers and admins. The rules are in `core/invoices.py` and
`core/tax_receipts.py`; reading documents is in `routes/documents.py`.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import documents, invoices, payments, tax_receipts
from app.core.dependencies import get_current_user, require_roles
from app.core.payments import manual_paid_at
from app.core.worker import utcnow
from app.core.roles import FINANCE_ROLES
from app.db.database import get_session
from app.db.models import BillingContact, Document, User
from app.routes.documents import document_out
from app.routes.payment_requests import public_url
from app.schemas.documents import DocumentOut
from app.schemas.invoices import InvoiceIn, MarkPaidIn, PaymentLinkOut, TaxReceiptIn

log = logging.getLogger(__name__)

finance = require_roles(*FINANCE_ROLES)
router = APIRouter(
    prefix="/document",
    tags=["document"],
    dependencies=[Depends(get_current_user), Depends(finance)],
)


def _conflict(e: Exception) -> HTTPException:
    if isinstance(e, documents.IdentityIncomplete):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"message": str(e), "missing": e.missing},
        )
    return HTTPException(status.HTTP_409_CONFLICT, detail=str(e))


async def _invoice(session: AsyncSession, document_id: int) -> Document:
    """The invoice, its row locked until the commit and read afresh: a double
    click or a retried request then sees what the first one did."""
    doc = await session.scalar(
        select(Document)
        .where(Document.id == document_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if doc is None or doc.type != "invoice":
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    return doc


async def _fill(session: AsyncSession, doc: Document, body: InvoiceIn) -> None:
    if body.contact_id is not None:
        contact = await session.get(BillingContact, body.contact_id)
        if contact is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown contact_id"
            )
        invoices.copy_contact(doc, contact)
        # What is given replaces the contact's details on this invoice only.
        for field in ("recipient_name", "recipient_address", "recipient_siret"):
            if getattr(body, field) is not None:
                setattr(doc, field, getattr(body, field))
        if body.recipient_email is not None:
            doc.recipient_email = str(body.recipient_email)
    else:
        # Typed in: exactly what is given, so nothing of a previous contact stays.
        doc.contact_id = None
        doc.recipient_name = body.recipient_name
        doc.recipient_address = body.recipient_address
        doc.recipient_siret = body.recipient_siret
        doc.recipient_email = str(body.recipient_email) if body.recipient_email else None
    doc.due_at = body.due_at
    doc.updated_at = utcnow()
    invoices.set_lines(
        doc, [(ln.label, ln.quantity, ln.unit_cents) for ln in body.lines]
    )


@router.post(
    "/invoice",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Draft an invoice to a third party (treasurer or admin)",
)
async def create_invoice(
    body: InvoiceIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    doc = Document(type="invoice", status="draft", created_by=current_user.id)
    await _fill(session, doc, body)
    session.add(doc)
    await session.commit()
    log.info("User %d drafted invoice %d", current_user.id, doc.id)
    return await document_out(session, doc)


@router.put(
    "/{document_id}",
    response_model=DocumentOut,
    summary="Change an invoice draft (treasurer or admin). Issued documents never change",
)
async def update_invoice(
    document_id: int,
    body: InvoiceIn,
    session: AsyncSession = Depends(get_session),
):
    doc = await _invoice(session, document_id)
    if doc.status != "draft":
        raise _conflict(documents.DocumentConflict("Only a draft can be changed"))
    await _fill(session, doc, body)
    await session.commit()
    return await document_out(session, doc)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an invoice draft (treasurer or admin). Issued documents are never deleted",
)
async def delete_invoice(document_id: int, session: AsyncSession = Depends(get_session)):
    doc = await _invoice(session, document_id)
    if doc.status != "draft":
        raise _conflict(
            documents.DocumentConflict("An issued invoice is canceled, never deleted")
        )
    await session.delete(doc)
    await session.commit()


@router.post(
    "/{document_id}/issue",
    response_model=DocumentOut,
    summary="Issue an invoice draft: numbered, frozen and emailed (treasurer or admin)",
    responses={409: {"description": "Not a draft, or the association's identity lacks `missing`"}},
)
async def issue_invoice(
    document_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    doc = await _invoice(session, document_id)
    try:
        await invoices.issue_invoice(session, doc, current_user.id)
    except (documents.DocumentConflict, documents.IdentityIncomplete) as e:
        await session.rollback()
        raise _conflict(e)
    await session.commit()
    return await document_out(session, doc)


@router.post(
    "/{document_id}/mark-paid",
    response_model=DocumentOut,
    summary="Record an invoice's payment received by hand (treasurer or admin)",
)
async def mark_paid(
    document_id: int,
    body: MarkPaidIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    doc = await _invoice(session, document_id)
    try:
        await invoices.mark_paid(
            session, doc, body.method, manual_paid_at(body.paid_at), current_user.id
        )
    except documents.DocumentConflict as e:
        await session.rollback()
        raise _conflict(e)
    await session.refresh(doc)
    return await document_out(session, doc)


@router.post(
    "/{document_id}/payment-link",
    response_model=PaymentLinkOut,
    summary="A public link paying the invoice by card (treasurer or admin)",
)
async def payment_link(
    document_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    doc = await _invoice(session, document_id)
    try:
        r = await invoices.payment_link(session, doc, current_user.id)
    except documents.DocumentConflict as e:
        await session.rollback()
        raise _conflict(e)
    await session.commit()
    log.info("User %d opened payment request %d for invoice %d", current_user.id, r.id, doc.id)
    return PaymentLinkOut(request_id=r.id, url=public_url(r.public_token))


@router.post(
    "/{document_id}/cancel",
    response_model=DocumentOut,
    summary="Cancel an issued, unpaid invoice with a credit note (treasurer or admin)",
)
async def cancel_invoice(
    document_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    doc = await _invoice(session, document_id)
    try:
        await invoices.cancel(session, doc, current_user.id)
    except documents.DocumentConflict as e:
        await session.rollback()
        raise _conflict(e)
    await session.commit()
    return await document_out(session, doc)


@router.post(
    "/payment/{payment_id}/tax-receipt",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Issue the tax receipt of a donation (treasurer or admin), when tax receipts are on",
)
async def issue_tax_receipt(
    payment_id: int,
    body: TaxReceiptIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    # Locked: two requests can't both pass the "already has one" check.
    payment = await payments.locked(session, payment_id)
    if payment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Payment not found")
    try:
        doc = await tax_receipts.issue_for(
            session, payment, body.address, body.is_company, current_user.id
        )
    except (tax_receipts.TaxReceiptRefused, documents.IdentityIncomplete) as e:
        await session.rollback()
        raise _conflict(e)
    await session.commit()
    return await document_out(session, doc)
