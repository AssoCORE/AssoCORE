"""Expense categories, budget allocations and the spending summary (F12).

Everyone who may submit an expense reads the categories and the summary, so
they can plan; only finance roles (treasurer, admin) change them.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import expenses as rules
from app.core.payments import income_by_kind
from app.core.dependencies import require_roles
from app.core.finance import current_fiscal_year
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import EXPENSE_SUBMITTERS, FINANCE_ROLES
from app.db.database import get_session
from app.db.models import Budget, Expense, ExpenseCategory, User
from app.schemas.classes import Page
from app.schemas.expenses import (
    BudgetIn,
    BudgetOut,
    BudgetSummary,
    CategoryIn,
    CategoryOut,
    CategorySummary,
    CategoryUpdate,
    SummaryLine,
)

log = logging.getLogger(__name__)

finance = require_roles(*FINANCE_ROLES)
router = APIRouter(
    prefix="/budget",
    tags=["budget"],
    dependencies=[Depends(require_roles(*EXPENSE_SUBMITTERS))],
)

_TAKEN = HTTPException(status.HTTP_409_CONFLICT, detail="A category has that name")


async def _category(session: AsyncSession, category_id: int) -> ExpenseCategory:
    cat = await session.get(ExpenseCategory, category_id)
    if cat is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Category not found")
    return cat


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


@router.get(
    "/category/",
    response_model=Page[CategoryOut],
    summary="Expense categories, archived ones last",
)
async def list_categories(
    archived: bool | None = Query(
        None, description="Only archived, or only active ones"
    ),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(ExpenseCategory).order_by(
        ExpenseCategory.archived, ExpenseCategory.name
    )
    if archived is not None:
        stmt = stmt.where(ExpenseCategory.archived.is_(archived))
    return await paginate(session, stmt, limit, offset)


@router.post(
    "/category/",
    response_model=CategoryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a category (treasurer or admin)",
)
async def create_category(
    body: CategoryIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    cat = ExpenseCategory(name=body.name, archived=False)
    session.add(cat)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise _TAKEN
    log.info("User %d created expense category %d", current_user.id, cat.id)
    return cat


@router.put(
    "/category/{category_id}",
    response_model=CategoryOut,
    summary="Rename or archive a category (treasurer or admin)",
)
async def update_category(
    category_id: int,
    body: CategoryUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    cat = await _category(session, category_id)
    for key, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(cat, key, value)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise _TAKEN
    await session.refresh(cat)
    return cat


@router.delete(
    "/category/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a category no expense uses (treasurer or admin); archive the others",
)
async def delete_category(
    category_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    cat = await _category(session, category_id)
    if await session.scalar(
        select(func.count()).where(Expense.category_id == category_id)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Expenses use this category: archive it instead",
        )
    # Explicit: SQLite, in tests, ignores ON DELETE CASCADE.
    for b in (
        await session.execute(select(Budget).where(Budget.category_id == category_id))
    ).scalars():
        await session.delete(b)
    await session.delete(cat)
    await session.commit()
    log.info("User %d deleted expense category %d", current_user.id, category_id)


# ---------------------------------------------------------------------------
# Allocations
# ---------------------------------------------------------------------------


@router.put(
    "/{fiscal_year}/{category_id}",
    response_model=BudgetOut,
    summary="Set a category's budget for a fiscal year (treasurer or admin)",
)
async def set_budget(
    fiscal_year: int,
    category_id: int,
    body: BudgetIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    await _category(session, category_id)
    row = await session.scalar(
        select(Budget).where(
            Budget.category_id == category_id, Budget.fiscal_year == fiscal_year
        )
    )
    if row is None:
        row = Budget(category_id=category_id, fiscal_year=fiscal_year)
        session.add(row)
    row.allocated_cents = body.allocated_cents
    await session.commit()
    log.info(
        "User %d set the %d budget of category %d",
        current_user.id,
        fiscal_year,
        category_id,
    )
    return BudgetOut(
        category_id=category_id,
        fiscal_year=fiscal_year,
        allocated_cents=row.allocated_cents,
    )


@router.delete(
    "/{fiscal_year}/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a category's budget for a fiscal year (treasurer or admin)",
)
async def delete_budget(
    fiscal_year: int,
    category_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(finance),
):
    row = await session.scalar(
        select(Budget).where(
            Budget.category_id == category_id, Budget.fiscal_year == fiscal_year
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No budget set")
    await session.delete(row)
    await session.commit()


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def _line(line: rules.Line) -> dict:
    return {
        "allocated": line.allocated,
        "committed": line.committed,
        "spent": line.spent,
        "remaining": line.remaining,
    }


@router.get(
    "/summary",
    response_model=BudgetSummary,
    summary="Allocated, committed, spent and remaining, per category and in total; income and balance for finance roles",
)
async def get_summary(
    fiscal_year: int | None = Query(None, description="The current one by default"),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_roles(*EXPENSE_SUBMITTERS)),
):
    year = (
        fiscal_year if fiscal_year is not None else await current_fiscal_year(session)
    )
    s = await rules.summary(session, year)
    cats = {
        c.id: c
        for c in (
            await session.execute(
                select(ExpenseCategory).where(ExpenseCategory.id.in_(list(s.lines)))
            )
        ).scalars()
    }
    income = income_total = balance = None
    if rules.is_finance(current_user):
        income = await income_by_kind(session, year)
        income_total = sum(income.values())
        balance = income_total - s.total.spent
    return BudgetSummary(
        fiscal_year=year,
        income=income,
        income_total=income_total,
        balance=balance,
        categories=[
            CategorySummary(
                category_id=cid,
                category_name=cats[cid].name,
                archived=cats[cid].archived,
                **_line(line),
            )
            for cid, line in sorted(s.lines.items(), key=lambda kv: cats[kv[0]].name)
        ],
        total=SummaryLine(**_line(s.total)),
    )
