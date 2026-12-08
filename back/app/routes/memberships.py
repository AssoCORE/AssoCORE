"""Membership plans and periods (F11, #292). Paying dues is in `dues.py`; the
rules in `core/dues.py`.
"""

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dues
from app.core.dependencies import get_current_user, require_roles
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import FINANCE_ROLES
from app.db.database import get_session
from app.db.models import (
    Membership,
    MembershipPlan,
    Payment,
    StripeCustomer,
    Subscription,
    User,
)
from app.schemas.classes import Page
from app.schemas.dues import (
    MemberStatus,
    MemberStatusOut,
    MembershipOut,
    MyMembership,
    PlanIn,
    PlanOut,
    PlanUpdate,
    SubscriptionOut,
    check_period,
)
from app.schemas.members import MemberCard

log = logging.getLogger(__name__)

finance = require_roles(*FINANCE_ROLES)
router = APIRouter(
    prefix="/membership",
    tags=["membership"],
    dependencies=[Depends(get_current_user)],
)

# Changing one of these changes what a subscription bills: a new Stripe Price.
BILLED = ("name", "amount_cents", "period", "rolling_interval", "rolling_count")


def _is_finance(user: User) -> bool:
    return any(r.name in FINANCE_ROLES for r in user.roles)


def _period_out(m: Membership) -> MembershipOut:
    return MembershipOut(
        id=m.id,
        plan=m.plan.name if m.plan else None,
        valid_from=m.valid_from,
        valid_until=m.valid_until,
        by_subscription=m.subscription_id is not None,
        payment_id=m.payment_id,
    )


def _sub_out(s: Subscription) -> SubscriptionOut:
    return SubscriptionOut(
        id=s.id,
        plan=s.plan.name if s.plan else None,
        status=s.status,
        current_period_end=s.current_period_end,
        cancel_at_period_end=s.cancel_at_period_end,
    )


async def _plan(session: AsyncSession, plan_id: int) -> MembershipPlan:
    plan = await session.get(MembershipPlan, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Plan not found")
    return plan


# --- plans (before /{...} routes) ---


@router.get("/plan/", response_model=Page[PlanOut], summary="Membership plans on offer")
async def list_plans(
    include_archived: bool = Query(False, description="Finance roles only"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = select(MembershipPlan).order_by(
        MembershipPlan.amount_cents, MembershipPlan.id
    )
    if not (include_archived and _is_finance(current_user)):
        stmt = stmt.where(MembershipPlan.active.is_(True))
    return await paginate(session, stmt, limit, offset)


@router.post(
    "/plan/",
    response_model=PlanOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a plan (treasurer or admin)",
)
async def create_plan(
    body: PlanIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    plan = MembershipPlan(**body.model_dump(), active=True)
    session.add(plan)
    await session.commit()
    await session.refresh(plan)
    log.info("User %d added membership plan %d", current_user.id, plan.id)
    return plan


@router.put(
    "/plan/{plan_id}",
    response_model=PlanOut,
    summary="Edit or archive a plan (treasurer or admin)",
)
async def update_plan(
    plan_id: int,
    body: PlanUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    plan = await _plan(session, plan_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("period") == "fiscal_year":
        changes.setdefault("rolling_interval", None)
        changes.setdefault("rolling_count", None)
    merged = {
        k: changes.get(k, getattr(plan, k))
        for k in ("period", "rolling_interval", "rolling_count")
    }
    try:
        check_period(
            merged["period"], merged["rolling_interval"], merged["rolling_count"]
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    if any(k in changes and changes[k] != getattr(plan, k) for k in BILLED):
        plan.stripe_product_id = plan.stripe_recurring_price_id = None
    for key, value in changes.items():
        setattr(plan, key, value)
    await session.commit()
    await session.refresh(plan)
    log.info("User %d edited membership plan %d", current_user.id, plan.id)
    return plan


@router.delete(
    "/plan/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a plan nobody used (treasurer or admin); archive the others",
)
async def delete_plan(
    plan_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    plan = await _plan(session, plan_id)
    for model in (Membership, Subscription, Payment):
        if await session.scalar(
            select(model.id).where(model.plan_id == plan.id).limit(1)
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="This plan was used: archive it instead",
            )
    await session.delete(plan)
    await session.commit()
    log.info("User %d deleted membership plan %d", current_user.id, plan_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- members ---


@router.get("/me", response_model=MyMembership, summary="My membership and dues")
async def my_membership(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    periods = (
        (
            await session.execute(
                select(Membership)
                .where(Membership.user_id == current_user.id)
                .order_by(Membership.valid_until.desc(), Membership.id.desc())
            )
        )
        .scalars()
        .all()
    )
    now = await dues.current(session, current_user.id)
    sub = await session.scalar(
        select(Subscription)
        .where(
            Subscription.user_id == current_user.id, Subscription.status != "incomplete"
        )
        .order_by(Subscription.ended_at.is_not(None), Subscription.id.desc())
        .limit(1)
    )
    return MyMembership(
        up_to_date=now is not None,
        current=_period_out(now) if now else None,
        periods=[_period_out(m) for m in periods],
        subscription=_sub_out(sub) if sub else None,
        can_manage_billing=await session.get(StripeCustomer, current_user.id)
        is not None,
    )


@router.get(
    "/",
    response_model=Page[MemberStatusOut],
    summary="Who is up to date (treasurer or admin)",
    dependencies=[Depends(finance)],
)
async def list_members(
    status_: MemberStatus | None = Query(None, alias="status"),
    q: str | None = Query(None, max_length=100, description="In names and username"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    today = date.today()
    last = (
        select(func.max(Membership.valid_until))
        .where(Membership.user_id == User.id)
        .correlate(User)
        .scalar_subquery()
    )
    covered = (
        select(Membership.id)
        .where(
            Membership.user_id == User.id,
            Membership.valid_from <= today,
            Membership.valid_until >= today,
        )
        .exists()
    )
    stmt = select(User).order_by(User.name, User.firstname, User.id)
    if status_ == "up_to_date":
        stmt = stmt.where(covered)
    elif status_ == "expired":
        stmt = stmt.where(last.is_not(None), ~covered)
    elif status_ == "never":
        stmt = stmt.where(last.is_(None))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            User.name.ilike(like)
            | User.firstname.ilike(like)
            | User.username.ilike(like)
        )
    page = await paginate(session, stmt, limit, offset)
    items = []
    for user in page["items"]:
        until = await dues.last_until(session, user.id)
        now = await dues.current(session, user.id, today)
        items.append(
            MemberStatusOut(
                member=MemberCard.model_validate(user),
                status="up_to_date" if now else ("expired" if until else "never"),
                valid_until=until,
            )
        )
    page["items"] = items
    return page
