"""Payments (F11): my payments; for finance roles, every payment, manual
payments and refunds. The webhook is in `payment_webhook.py`; the rules in
`core/payments.py`.
"""

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import donations
from app.core import payments as rules
from app.core.dependencies import get_current_user, require_roles
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import FINANCE_ROLES
from app.core.stripe_client import StripeUnavailable
from app.db.database import get_session
from app.db.models import Payment, User
from app.schemas.classes import Page
from app.schemas.members import MemberCard
from app.schemas.payments import (
    Kind,
    ManualPaymentIn,
    Method,
    PaymentOut,
    RefundIn,
    Status,
)

log = logging.getLogger(__name__)

finance = require_roles(*FINANCE_ROLES)
router = APIRouter(
    prefix="/payment", tags=["payment"], dependencies=[Depends(get_current_user)]
)


def _is_finance(user: User) -> bool:
    return any(r.name in FINANCE_ROLES for r in user.roles)


async def _card(session: AsyncSession, user_id: int | None) -> MemberCard | None:
    if user_id is None:
        return None
    user = await session.get(User, user_id)
    return MemberCard.model_validate(user) if user is not None else None


async def _out(session: AsyncSession, p: Payment) -> PaymentOut:
    return PaymentOut(
        id=p.id,
        kind=p.kind,
        method=p.method,
        status=p.status,
        amount_cents=p.amount_cents,
        refunded_cents=p.refunded_cents,
        description=p.description,
        user=MemberCard.model_validate(p.user) if p.user is not None else None,
        payer_name=p.payer_name,
        payer_email=p.payer_email,
        plan_id=p.plan_id,
        event_id=p.event_id,
        request_id=p.request_id,
        note=p.note,
        created_at=p.created_at,
        paid_at=p.paid_at,
        fiscal_year=p.fiscal_year,
        recorded_by=await _card(session, p.recorded_by),
        message=(
            await donations.message_of(session, p.id) if p.kind == "donation" else None
        ),
    )


async def _page(session, stmt, limit, offset) -> dict:
    page = await paginate(session, stmt, limit, offset)
    page["items"] = [await _out(session, p) for p in page["items"]]
    return page


def _error(e: rules.PaymentError) -> HTTPException:
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(e, rules.PaymentConflict)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(code, detail=str(e))


_STRIPE_DOWN = HTTPException(
    status.HTTP_503_SERVICE_UNAVAILABLE, detail="Stripe is unavailable, try again later"
)


@router.get("/me", response_model=Page[PaymentOut], summary="My payments")
async def my_payments(
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Payment)
        .where(Payment.user_id == current_user.id)
        .order_by(Payment.created_at.desc(), Payment.id.desc())
    )
    return await _page(session, stmt, limit, offset)


@router.get(
    "/",
    response_model=Page[PaymentOut],
    summary="Every payment (treasurer or admin)",
    dependencies=[Depends(finance)],
)
async def list_payments(
    kind: Kind | None = None,
    status_: Status | None = Query(None, alias="status"),
    method: Method | None = None,
    fiscal_year: int | None = None,
    from_: date | None = Query(None, alias="from", description="Started on or after"),
    to: date | None = Query(None, description="Started on or before"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Payment).order_by(Payment.created_at.desc(), Payment.id.desc())
    if kind is not None:
        stmt = stmt.where(Payment.kind == kind)
    if status_ is not None:
        stmt = stmt.where(Payment.status == status_)
    if method is not None:
        stmt = stmt.where(Payment.method == method)
    if fiscal_year is not None:
        stmt = stmt.where(Payment.fiscal_year == fiscal_year)
    if from_ is not None:
        stmt = stmt.where(func.date(Payment.created_at) >= from_)
    if to is not None:
        stmt = stmt.where(func.date(Payment.created_at) <= to)
    return await _page(session, stmt, limit, offset)


@router.post(
    "/manual",
    response_model=PaymentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Record money received by hand: cash, cheque or transfer (treasurer or admin)",
)
async def manual_payment(
    body: ManualPaymentIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    kind = rules.kind_of(body.kind)
    if kind is None or kind.manual is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{body.kind} payments can't be recorded by hand yet",
        )
    if body.user_id is not None and await session.get(User, body.user_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown member"
        )
    target = rules.ManualTarget(
        user_id=body.user_id,
        payer_name=body.payer_name,
        payer_email=str(body.payer_email) if body.payer_email else None,
        plan_id=body.plan_id,
        event_id=body.event_id,
        request_id=body.request_id,
    )
    try:
        prepared = await kind.manual(session, target)
        if prepared.amount_cents is None:
            amount = rules.check_free_amount(body.amount_cents)
        elif body.amount_cents not in (None, prepared.amount_cents):
            raise rules.PaymentError(f"This costs {prepared.amount_cents} cents")
        else:
            amount = prepared.amount_cents
    except rules.PaymentError as e:
        raise _error(e)
    payment = Payment(
        kind=body.kind,
        method=body.method,
        status="pending",
        amount_cents=amount,
        refunded_cents=0,
        user_id=body.user_id,
        # A member's name comes from their account until it is deleted.
        payer_name=None if body.user_id else body.payer_name,
        payer_email=None if body.user_id else target.payer_email,
        description=prepared.description[:255],
        plan_id=body.plan_id,
        event_id=body.event_id,
        request_id=body.request_id,
        recorded_by=current_user.id,
        note=body.note,
    )
    session.add(payment)
    await session.flush()
    await rules.succeed(session, payment, rules.manual_paid_at(body.paid_at))
    log.info("User %d recorded manual payment %d", current_user.id, payment.id)
    await session.refresh(payment)
    return await _out(session, payment)


@router.get("/{payment_id}", response_model=PaymentOut, summary="One payment")
async def get_payment(
    payment_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    p = await session.get(Payment, payment_id)
    if p is None or not (p.user_id == current_user.id or _is_finance(current_user)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Payment not found")
    return await _out(session, p)


@router.post(
    "/{payment_id}/refund",
    response_model=PaymentOut,
    summary="Refund a payment, all of what is left by default (treasurer or admin)",
)
async def refund_payment(
    payment_id: int,
    body: RefundIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    try:
        payment = await rules.refund(
            session, payment_id, body.amount_cents, current_user.id
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Payment not found")
    except rules.PaymentError as e:
        await session.rollback()
        raise _error(e)
    except StripeUnavailable:
        await session.rollback()
        log.warning(
            "Stripe refused the refund of payment %d", payment_id, exc_info=True
        )
        raise _STRIPE_DOWN
    return await _out(session, payment)
