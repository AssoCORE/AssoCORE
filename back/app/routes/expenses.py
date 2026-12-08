"""Expense requests and their receipts (F12).

Staff, `communication`, treasurers and admins submit requests and see their own;
finance roles (treasurer, admin) see every request and decide them, never their
own. The rules are in `core/expenses.py`.
"""

import asyncio
import csv
import io
import logging
import posixpath
from datetime import date
from urllib.parse import quote
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core import expenses as rules
from app.core.dependencies import require_roles
from app.core.finance import current_fiscal_year
from app.core.images import InvalidImage, reencode
from app.core.messaging import sniff
from app.core.notifications import notify_many
from app.core.payments import RECORDED
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import EXPENSE_SUBMITTERS
from app.core.worker import utcnow
from app.db.database import get_session
from app.db.models import (
    Event,
    Expense,
    ExpenseCategory,
    ExpenseReceipt,
    Payment,
    User,
)
from app.schemas.classes import Page
from app.schemas.expenses import (
    ApproveIn,
    ExpenseIn,
    ExpenseOut,
    ExpenseUpdate,
    Kind,
    MarkPaidIn,
    ReceiptOut,
    RejectIn,
    Status,
)
from app.schemas.members import MemberCard

log = logging.getLogger(__name__)

submitter = require_roles(*EXPENSE_SUBMITTERS)
router = APIRouter(
    prefix="/expense", tags=["expense"], dependencies=[Depends(submitter)]
)

# Sent with every receipt, errors included (F7's preview rules): the browser never
# guesses a type, and a document opened directly runs no script.
_FILE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox",
    "Cache-Control": "private, max-age=3600",
}


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="Expense not found")


def _card(user: User | None) -> MemberCard | None:
    return MemberCard.model_validate(user) if user is not None else None


def _out(e: Expense, user: User) -> ExpenseOut:
    mine = e.requester_id == user.id
    return ExpenseOut(
        id=e.id,
        kind=e.kind,
        status=e.status,
        requester=_card(e.requester),
        beneficiary_name=e.beneficiary_name,
        category_id=e.category_id,
        category_name=e.category.name,
        title=e.title,
        reason=e.reason,
        amount_cents=e.amount_cents,
        spent_on=e.spent_on,
        event_id=e.event_id,
        fiscal_year=e.fiscal_year,
        decided_by=_card(e.decider),
        decided_at=e.decided_at,
        decision_note=e.decision_note,
        paid_at=e.paid_at,
        payment_reference=e.payment_reference,
        created_at=e.created_at,
        updated_at=e.updated_at,
        receipts=[ReceiptOut.model_validate(r) for r in e.receipts],
        can_edit=mine and e.status == "pending",
        can_decide=rules.is_finance(user) and not mine,
    )


async def _visible(session: AsyncSession, expense_id: int, user: User) -> Expense:
    """The request, if the caller is its requester or holds a finance role; 404 otherwise."""
    e = await session.get(Expense, expense_id)
    if e is None or not (e.requester_id == user.id or rules.is_finance(user)):
        raise _not_found()
    return e


async def _reload(session: AsyncSession, e: Expense) -> Expense:
    await session.refresh(e)
    await session.refresh(e, ["requester", "decider", "category", "receipts"])
    return e


async def _check_refs(session: AsyncSession, category_id: int | None, event_id):
    if category_id is not None:
        cat = await session.get(ExpenseCategory, category_id)
        if cat is None or cat.archived:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Unknown or archived category",
            )
    if event_id is not None and await session.get(Event, event_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown event"
        )


def _require_finance(user: User) -> None:
    if not rules.is_finance(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only the treasurer or an admin decides"
        )


def _deciding(e: Expense, user: User, *expected: str) -> None:
    """Separation of duties, then the status the transition starts from."""
    _require_finance(user)
    if e.requester_id == user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Another treasurer or an admin must decide your own request",
        )
    if e.status not in expected:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"The request is {e.status}"
        )


async def _tell_requester(session: AsyncSession, e: Expense, text: str, by: User):
    if e.requester_id is not None:
        await notify_many(session, [e.requester_id], text, by.id, link=rules.link(e.id))


def _disposition(kind: str, filename: str) -> str:
    ascii_name = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\;' else "_"
        for c in filename
    )
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------


@router.get("/receipt/{receipt_id}", summary="A receipt, inline (PDF or image)")
async def get_receipt(
    receipt_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    r = await session.get(ExpenseReceipt, receipt_id)
    if r is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Receipt not found", headers=_FILE_HEADERS
        )
    try:
        await _visible(session, r.expense_id, current_user)
    except HTTPException:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Receipt not found", headers=_FILE_HEADERS
        )
    try:
        data = await app_files.get(r.nc_path)
    except Exception:
        log.warning("Could not read receipt %d", r.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File storage unavailable",
            headers=_FILE_HEADERS,
        )
    return Response(
        content=data,
        media_type=r.content_type,
        headers={
            **_FILE_HEADERS,
            "Content-Disposition": _disposition("inline", r.filename),
        },
    )


@router.delete(
    "/receipt/{receipt_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a receipt from a pending request",
)
async def delete_receipt(
    receipt_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    r = await session.get(ExpenseReceipt, receipt_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Receipt not found")
    e = await _visible(session, r.expense_id, current_user)
    if e.status != "pending":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Receipts of a decided request are accounting records",
        )
    path = r.nc_path
    await session.delete(r)
    await session.commit()
    log.info(
        "User %d removed receipt %d from expense %d", current_user.id, receipt_id, e.id
    )
    await rules.remove_files([path])


@router.post(
    "/{expense_id}/receipts",
    response_model=ReceiptOut,
    status_code=status.HTTP_201_CREATED,
    summary="Attach a receipt or supplier invoice (PDF or photo, 10 MB at most)",
)
async def upload_receipt(
    expense_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    e = await _visible(session, expense_id, current_user)
    if e.status not in ("pending", "approved"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"The request is {e.status}"
        )
    if len(e.receipts) >= rules.RECEIPTS_PER_EXPENSE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"At most {rules.RECEIPTS_PER_EXPENSE} receipts per request",
        )
    data = await file.read(rules.RECEIPT_MAX_BYTES + 1)
    if len(data) > rules.RECEIPT_MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="File too large")
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Empty file")
    content_type = sniff(data)
    if content_type not in rules.RECEIPT_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="A receipt is a PDF or a photo",
        )
    filename = rules.clean_filename(file.filename)
    if content_type != "application/pdf":
        # Photos lose their metadata (GPS position, camera) before anyone sees them.
        try:
            # In a thread: up to a second of CPU that would hold every other request.
            image = await asyncio.to_thread(reencode, data, rules.RECEIPT_MAX_BYTES)
        except InvalidImage:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unreadable image"
            )
        data, content_type = image.data, image.content_type
        stem = posixpath.splitext(filename)[0] or "justificatif"
        filename = f"{stem[:200]}.{image.extension}"
    path = f"{rules.folder_of(e)}/{uuid4().hex}"
    try:
        await app_files.put(path, data)
    except Exception:
        log.warning("Could not store a receipt for expense %d", e.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
        )
    receipt = ExpenseReceipt(
        expense_id=e.id,
        uploaded_by=current_user.id,
        filename=filename,
        content_type=content_type,
        size=len(data),
        nc_path=path,
    )
    session.add(receipt)
    await session.commit()
    await session.refresh(receipt)
    return ReceiptOut.model_validate(receipt)


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


@router.post(
    "/",
    response_model=ExpenseOut,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a purchase request or an expense claim",
)
async def create_expense(
    body: ExpenseIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    await _check_refs(session, body.category_id, body.event_id)
    e = Expense(
        **body.model_dump(),
        requester_id=current_user.id,
        fiscal_year=await current_fiscal_year(session, body.spent_on),
        status="pending",
    )
    session.add(e)
    await session.commit()
    log.info("User %d submitted expense %d", current_user.id, e.id)
    e = await _reload(session, e)
    out = _out(e, current_user)
    recipients = [i for i in await rules.finance_ids(session) if i != current_user.id]
    await notify_many(
        session,
        recipients,
        f"Nouvelle demande de dépense : {out.title}",
        current_user.id,
        link=rules.link(out.id),
    )
    return out


@router.get(
    "/",
    response_model=Page[ExpenseOut],
    summary="Requests: my own, or every one for the treasurer and admins",
)
async def list_expenses(
    status_: Status | None = Query(None, alias="status"),
    kind: Kind | None = None,
    category_id: int | None = None,
    fiscal_year: int | None = None,
    from_: date | None = Query(None, alias="from", description="Submitted on or after"),
    to: date | None = Query(None, description="Submitted on or before"),
    mine: bool = Query(
        False, description="Only my own (finance roles see all otherwise)"
    ),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    stmt = select(Expense).order_by(Expense.created_at.desc(), Expense.id.desc())
    if mine or not rules.is_finance(current_user):
        stmt = stmt.where(Expense.requester_id == current_user.id)
    if status_ is not None:
        stmt = stmt.where(Expense.status == status_)
    if kind is not None:
        stmt = stmt.where(Expense.kind == kind)
    if category_id is not None:
        stmt = stmt.where(Expense.category_id == category_id)
    if fiscal_year is not None:
        stmt = stmt.where(Expense.fiscal_year == fiscal_year)
    if from_ is not None:
        stmt = stmt.where(func.date(Expense.created_at) >= from_)
    if to is not None:
        stmt = stmt.where(func.date(Expense.created_at) <= to)
    return await paginate(
        session, stmt, limit, offset, transform=lambda e: _out(e, current_user)
    )


def _csv_cell(value: str | None) -> str:
    value = value or ""
    # A cell starting with = + - @ would run as a formula in a spreadsheet.
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def _euros(cents: int) -> str:
    return f"{cents / 100:.2f}"


@router.get(
    "/export.csv",
    summary="The year's paid expenses and income, for the accountant (treasurer or admin)",
    response_class=Response,
)
async def export_csv(
    fiscal_year: int | None = Query(None, description="The current one by default"),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    if not rules.is_finance(current_user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only the treasurer or an admin exports"
        )
    year = (
        fiscal_year if fiscal_year is not None else await current_fiscal_year(session)
    )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "date",
            "type",
            "kind",
            "category",
            "label",
            "counterparty",
            "amount_eur",
            "refunded_eur",
            "net_eur",
            "method",
            "reference",
        ]
    )
    lines = []
    expenses = (
        await session.execute(
            select(Expense).where(Expense.status == "paid", Expense.fiscal_year == year)
        )
    ).scalars()
    for e in expenses:
        lines.append(
            (
                e.paid_at.isoformat(),
                "expense",
                e.kind,
                e.category.name,
                e.title,
                e.beneficiary_name,
                _euros(e.amount_cents),
                _euros(0),
                _euros(-e.amount_cents),
                "",
                e.payment_reference,
            )
        )
    received = (
        await session.execute(
            select(Payment).where(
                Payment.status.in_(RECORDED), Payment.fiscal_year == year
            )
        )
    ).scalars()
    for p in received:
        payer = p.payer_name or (
            rules.full_name(p.user) if p.user is not None else None
        )
        lines.append(
            (
                p.paid_at.date().isoformat(),
                "income",
                p.kind,
                "",
                p.description,
                payer,
                _euros(p.amount_cents),
                _euros(p.refunded_cents),
                _euros(p.amount_cents - p.refunded_cents),
                p.method,
                p.stripe_payment_intent_id or "",
            )
        )
    # Free text goes through _csv_cell; amounts don't, or a negative one would
    # gain a quote.
    text = {3, 4, 5, 10}
    for line in sorted(lines, key=lambda row: (row[0], row[1])):
        writer.writerow(
            [_csv_cell(v) if i in text else (v or "") for i, v in enumerate(line)]
        )
    log.info("User %d exported the accounts of fiscal year %d", current_user.id, year)
    return Response(
        content=out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="comptes-{year}.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{expense_id}", response_model=ExpenseOut, summary="One request")
async def get_expense(
    expense_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    return _out(await _visible(session, expense_id, current_user), current_user)


@router.put(
    "/{expense_id}",
    response_model=ExpenseOut,
    summary="Edit my request while it is pending",
)
async def update_expense(
    expense_id: int,
    body: ExpenseUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    e = await _visible(session, expense_id, current_user)
    if e.requester_id != current_user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only the requester edits a request"
        )
    if e.status != "pending":
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"The request is {e.status}"
        )
    changes = body.model_dump(exclude_unset=True)
    await _check_refs(session, changes.get("category_id"), changes.get("event_id"))
    for key, value in changes.items():
        setattr(e, key, value)
    if "spent_on" in changes:
        e.fiscal_year = await current_fiscal_year(
            session, e.spent_on or e.created_at.date()
        )
    await session.commit()
    return _out(await _reload(session, e), current_user)


@router.post(
    "/{expense_id}/cancel",
    response_model=ExpenseOut,
    summary="Withdraw my pending request, or drop an approved one (treasurer or admin)",
)
async def cancel_expense(
    expense_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    e = await _visible(session, expense_id, current_user)
    if e.status == "approved":
        # A purchase that won't happen: it stops holding the budget, and the
        # closed-request purge counts from now.
        _require_finance(current_user)
    elif e.status != "pending":
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"The request is {e.status}"
        )
    elif e.requester_id != current_user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only the requester cancels a request"
        )
    e.status, e.decided_at = "canceled", utcnow()
    await session.commit()
    log.info("User %d canceled expense %d", current_user.id, e.id)
    e = await _reload(session, e)
    out = _out(e, current_user)
    if e.requester_id != current_user.id:
        await _tell_requester(
            session, e, f"Votre demande « {out.title} » a été annulée.", current_user
        )
    return out


@router.post(
    "/{expense_id}/approve",
    response_model=ExpenseOut,
    summary="Approve a request (treasurer or admin, never one's own)",
)
async def approve_expense(
    expense_id: int,
    body: ApproveIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    e = await _visible(session, expense_id, current_user)
    _deciding(e, current_user, "pending")
    if e.kind == "reimbursement" and not e.receipts:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="An expense claim needs its receipt before approval",
        )
    remaining = await rules.remaining_before(session, e)
    if e.amount_cents > remaining and not body.decision_note:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Over budget: explain the approval in decision_note",
                "remaining_cents": remaining,
            },
        )
    e.status, e.decided_by, e.decided_at = "approved", current_user.id, utcnow()
    e.decision_note = body.decision_note
    await session.commit()
    log.info("User %d approved expense %d", current_user.id, e.id)
    e = await _reload(session, e)
    out = _out(e, current_user)
    await _tell_requester(
        session, e, f"Votre demande « {out.title} » a été approuvée.", current_user
    )
    return out


@router.post(
    "/{expense_id}/reject",
    response_model=ExpenseOut,
    summary="Reject a request, saying why (treasurer or admin, never one's own)",
)
async def reject_expense(
    expense_id: int,
    body: RejectIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    e = await _visible(session, expense_id, current_user)
    _deciding(e, current_user, "pending")
    e.status, e.decided_by, e.decided_at = "rejected", current_user.id, utcnow()
    e.decision_note = body.decision_note
    await session.commit()
    log.info("User %d rejected expense %d", current_user.id, e.id)
    e = await _reload(session, e)
    out = _out(e, current_user)
    await _tell_requester(
        session, e, f"Votre demande « {out.title} » a été refusée.", current_user
    )
    return out


@router.post(
    "/{expense_id}/mark-paid",
    response_model=ExpenseOut,
    summary="Record that the supplier was paid or the requester reimbursed",
)
async def mark_paid(
    expense_id: int,
    body: MarkPaidIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(submitter),
):
    e = await _visible(session, expense_id, current_user)
    _deciding(e, current_user, "approved")
    if not e.receipts:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Attach the supplier invoice or receipt first",
        )
    e.status, e.paid_at, e.payment_reference = (
        "paid",
        body.paid_at,
        body.payment_reference,
    )
    if e.kind == "reimbursement" and e.requester is not None:
        # The accounts must keep who was reimbursed after the account is gone.
        e.beneficiary_name = rules.full_name(e.requester)
    await session.commit()
    log.info("User %d marked expense %d paid", current_user.id, e.id)
    e = await _reload(session, e)
    out = _out(e, current_user)
    verb = "remboursée" if e.kind == "reimbursement" else "payée"
    await _tell_requester(
        session, e, f"Votre demande « {out.title} » a été {verb}.", current_user
    )
    return out
