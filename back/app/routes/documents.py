"""Documents (F10): mine, and for finance roles every one; their PDFs and
resending them. Nothing here edits or deletes an issued document. The rules are
in `core/documents.py`.
"""

import logging

from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core import documents as rules
from app.core.dependencies import get_current_user, require_roles
from app.core.invoices import is_overdue
from app.core.pagination import limit_param, offset_param, paginate
from app.core.rate_limit import limiter
from app.core.roles import FINANCE_ROLES
from app.db.database import get_session
from app.db.models import Document, DocumentDelivery, DocumentReference, User
from app.schemas.classes import Page
from app.schemas.documents import (
    DocumentLineOut,
    DocumentLinkOut,
    DocumentOut,
    DocumentStatus,
    DocumentType,
)

log = logging.getLogger(__name__)

finance = require_roles(*FINANCE_ROLES)
router = APIRouter(
    prefix="/document", tags=["document"], dependencies=[Depends(get_current_user)]
)


def is_finance(user: User) -> bool:
    return any(r.name in FINANCE_ROLES for r in user.roles)


def _link(d: Document) -> DocumentLinkOut:
    return DocumentLinkOut(id=d.id, type=d.type, number=d.number, total_cents=d.total_cents)


async def _references(
    session: AsyncSession, ids: list[int]
) -> tuple[dict[int, list[Document]], dict[int, list[Document]]]:
    """For each of `ids`: its credit notes, and what it corrects. Two queries
    whatever the number of documents."""
    notes: dict[int, list[Document]] = defaultdict(list)
    corrects: dict[int, list[Document]] = defaultdict(list)
    if not ids:
        return notes, corrects
    refs = (
        await session.execute(
            select(DocumentReference.document_id, DocumentReference.credit_note_id).where(
                or_(
                    DocumentReference.document_id.in_(ids),
                    DocumentReference.credit_note_id.in_(ids),
                )
            )
        )
    ).all()
    linked = {i for pair in refs for i in pair}
    docs = {
        d.id: d
        for d in (
            await session.execute(select(Document).where(Document.id.in_(linked)))
        ).scalars()
    }
    for doc_id, note_id in sorted(refs, key=lambda r: (r[0], r[1])):
        notes[doc_id].append(docs[note_id])
    for doc_id, note_id in sorted(refs, key=lambda r: (r[1], r[0])):
        corrects[note_id].append(docs[doc_id])
    return notes, corrects


async def document_out(
    session: AsyncSession,
    d: Document,
    references: tuple[dict[int, list[Document]], dict[int, list[Document]]] | None = None,
) -> DocumentOut:
    all_notes, all_corrects = references or await _references(session, [d.id])
    notes, corrects = all_notes.get(d.id, []), all_corrects.get(d.id, [])
    credited = -sum(n.total_cents for n in notes)
    state = None
    if credited > 0:
        state = "full" if credited >= d.total_cents else "partial"
    return DocumentOut(
        id=d.id,
        type=d.type,
        number=d.number,
        fiscal_year=d.fiscal_year,
        status=d.status,
        recipient_user_id=d.recipient_user_id,
        recipient_name=d.recipient_name,
        recipient_address=d.recipient_address,
        recipient_email=d.recipient_email,
        recipient_siret=d.recipient_siret,
        total_cents=d.total_cents,
        payment_id=d.payment_id,
        contact_id=d.contact_id,
        request_id=d.request_id,
        issued_at=d.issued_at,
        due_at=d.due_at,
        paid_at=d.paid_at,
        sent_at=d.sent_at,
        overdue=is_overdue(d),
        has_pdf=d.pdf_path is not None,
        lines=[
            DocumentLineOut(
                label=ln.label,
                quantity=ln.quantity,
                unit_cents=ln.unit_cents,
                total_cents=ln.quantity * ln.unit_cents,
            )
            for ln in d.lines
        ],
        credited_cents=credited,
        credit_state=state,
        credit_notes=[_link(n) for n in notes],
        corrects=[_link(c) for c in corrects],
    )


async def _page(session, stmt, limit, offset) -> dict:
    page = await paginate(session, stmt, limit, offset)
    refs = await _references(session, [d.id for d in page["items"]])
    page["items"] = [await document_out(session, d, refs) for d in page["items"]]
    return page


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="Document not found")


async def readable(session: AsyncSession, document_id: int, user: User) -> Document:
    """The document, if `user` may read it: its recipient (once issued) or finance.
    Anyone else gets 404, as if it didn't exist."""
    doc = await session.get(Document, document_id)
    if doc is None:
        raise _not_found()
    if is_finance(user):
        return doc
    if doc.recipient_user_id != user.id or doc.number is None:
        raise _not_found()
    return doc


@router.get("/me", response_model=Page[DocumentOut], summary="My documents")
async def my_documents(
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Document)
        .where(
            Document.recipient_user_id == current_user.id,
            Document.number.is_not(None),
        )
        .order_by(Document.issued_at.desc(), Document.id.desc())
    )
    return await _page(session, stmt, limit, offset)


@router.get(
    "/",
    response_model=Page[DocumentOut],
    summary="Every document (treasurer or admin)",
    dependencies=[Depends(finance)],
)
async def list_documents(
    type_: DocumentType | None = Query(None, alias="type"),
    status_: DocumentStatus | None = Query(None, alias="status"),
    fiscal_year: int | None = None,
    q: str | None = Query(
        None, max_length=100, description="Part of the number or the recipient's name"
    ),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    # Drafts (no number yet) first, then the newest.
    stmt = select(Document).order_by(
        Document.number.is_(None).desc(), Document.id.desc()
    )
    if type_ is not None:
        stmt = stmt.where(Document.type == type_)
    if status_ is not None:
        stmt = stmt.where(Document.status == status_)
    if fiscal_year is not None:
        stmt = stmt.where(Document.fiscal_year == fiscal_year)
    if q:
        stmt = stmt.where(
            or_(
                Document.number.icontains(q, autoescape=True),
                Document.recipient_name.icontains(q, autoescape=True),
            )
        )
    return await _page(session, stmt, limit, offset)


@router.get("/{document_id}", response_model=DocumentOut, summary="A document")
async def get_document(
    document_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return await document_out(
        session, await readable(session, document_id, current_user)
    )


@router.get(
    "/{document_id}/pdf",
    summary="A document's PDF, the copy stored when it was issued",
    responses={200: {"content": {"application/pdf": {}}}},
)
async def get_pdf(
    document_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> Response:
    doc = await readable(session, document_id, current_user)
    if doc.pdf_path is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="The PDF isn't ready yet, try again shortly"
        )
    try:
        data = await app_files.get(doc.pdf_path)
    except Exception:
        log.warning("Could not read the PDF of document %d", doc.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
        )
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{doc.number}.pdf"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/{document_id}/resend",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a document to its recipient again (the recipient or finance)",
)
@limiter.limit("5/hour")
async def resend(
    request: Request,
    document_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict:
    doc = await readable(session, document_id, current_user)
    if doc.number is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="A draft isn't sent")
    if await rules.recipient_address(session, doc) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="This recipient has no email address"
        )
    row = await session.scalar(
        select(DocumentDelivery)
        .where(DocumentDelivery.document_id == doc.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not rules.queue_delivery(session, doc, row):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="This document is being sent right now, try again in a minute",
        )
    await session.commit()
    log.info("User %d asked to resend document %d", current_user.id, doc.id)
    return {"queued": True}
