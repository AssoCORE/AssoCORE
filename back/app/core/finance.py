"""Finance rules shared by every finance feature (B0, #269): the fiscal year.

A fiscal year starts on the first day of the `fiscal_year_start_month` setting
(September by default, the school year) and is named after the year it starts
in: with September, `2026` runs from 2026-09-01 to 2027-08-31; with January it is
the calendar year.

Rows that belong to a fiscal year (budgets, documents, document counters) store
it explicitly, computed once with `fiscal_year_of()`, so changing the setting
never moves history from one year to another.

Changing the start month is refused once a document has been issued in the
current fiscal year: a mid-year change would make two number sequences overlap,
and French law requires gap-free invoice numbering. The feature that issues
documents (F10) registers the check with `@fiscal_year_lock`.
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FiscalYear:
    year: int
    start: date
    # The last day, included.
    end: date


def fiscal_year_of(day: date, start_month: int) -> int:
    """The fiscal year `day` falls in: the year its fiscal year started."""
    return day.year if day.month >= start_month else day.year - 1


def fiscal_year_bounds(year: int, start_month: int) -> FiscalYear:
    start = date(year, start_month, 1)
    next_start = date(year + 1, start_month, 1)
    return FiscalYear(year, start, next_start - timedelta(days=1))


def fiscal_year_containing(day: date, start_month: int) -> FiscalYear:
    return fiscal_year_bounds(fiscal_year_of(day, start_month), start_month)


async def current_fiscal_year(session: AsyncSession, day: date | None = None) -> int:
    """The fiscal year of `day` (today by default) under the current setting."""
    from app.core.settings import load_settings

    start_month = (await load_settings(session)).fiscal_year_start_month
    return fiscal_year_of(day or date.today(), start_month)


# ---------------------------------------------------------------------------
# Locking the start month
# ---------------------------------------------------------------------------

# Answers whether something numbered per fiscal year (an invoice, a receipt…)
# was already issued in `year`.
FiscalYearLock = Callable[[AsyncSession, int], Awaitable[bool]]
_locks: list[FiscalYearLock] = []


def fiscal_year_lock(check: FiscalYearLock) -> FiscalYearLock:
    """Register `check`: while it answers True for the current fiscal year, the
    start month can't change. Usable as a decorator."""
    _locks.append(check)
    return check


class FiscalYearLocked(Exception):
    def __init__(self, year: int):
        self.year = year
        super().__init__(
            f"Documents have already been issued in fiscal year {year}: "
            "its start month can't change until the next one"
        )


async def check_start_month_change(
    session: AsyncSession, new_month: int, today: date | None = None
) -> None:
    """Raise `FiscalYearLocked` if moving the start month to `new_month` would
    reshape a fiscal year that already has documents."""
    from app.core.settings import load_settings

    current = (await load_settings(session)).fiscal_year_start_month
    if new_month == current:
        return
    year = fiscal_year_of(today or date.today(), current)
    for check in list(_locks):
        if await check(session, year):
            raise FiscalYearLocked(year)
