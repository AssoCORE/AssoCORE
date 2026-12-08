"""Finance routes shared by every finance feature (B0, #269).

The fiscal year is readable by any logged-in user: budgets are shown to everyone
who may submit an expense, and they are displayed per fiscal year. Finance
routes that act on money are gated on `FINANCE_ROLES` in their own modules.
"""

from datetime import date as Date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.finance import fiscal_year_containing
from app.core.settings import load_settings
from app.db import get_session
from app.schemas.finance import FiscalYearOut

router = APIRouter(
    prefix="/finance", tags=["finance"], dependencies=[Depends(get_current_user)]
)


@router.get(
    "/fiscal-year",
    response_model=FiscalYearOut,
    summary="The fiscal year a date falls in (today by default), with its first and last day",
)
async def get_fiscal_year(
    date: Date | None = Query(None, description="Any day of the year wanted"),
    session: AsyncSession = Depends(get_session),
) -> FiscalYearOut:
    start_month = (await load_settings(session)).fiscal_year_start_month
    fy = fiscal_year_containing(date or Date.today(), start_month)
    return FiscalYearOut(year=fy.year, start=fy.start, end=fy.end)
