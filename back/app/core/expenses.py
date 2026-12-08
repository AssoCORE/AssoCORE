"""Expense requests and budgets (F12): the rules, the summary and their GDPR.

Two kinds of request, chosen per request:
- `purchase` (*demande d'achat*): approved before spending, the association pays
  the supplier. Its supplier invoice is required before it is marked paid.
- `reimbursement` (*note de frais*): the requester already paid. A receipt is
  required before it can be approved.

`pending` → `approved` | `rejected` → `paid`; the requester edits or cancels while
pending. Nobody decides their own request (separation of duties). Approving above
the category's remaining budget needs a `decision_note`.

Reimbursement happens off-platform: the treasurer pays from the bank's interface
and records the transfer reference. AssoCORE never stores bank details.

Receipts live in the admin Nextcloud under `AssoCORE/Expenses/<fiscal_year>/<id>/`
(`core/app_files.py`): they must outlive their requester, and members have no
personal space.
"""

import logging
import posixpath
import unicodedata
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.finance import current_fiscal_year
from app.core.roles import FINANCE_ROLES, ROLE_ADMIN, ROLE_TREASURER
from app.core.worker import poller, utcnow
from app.db.models import (
    Budget,
    Expense,
    ExpenseCategory,
    ExpenseReceipt,
    Role,
    User,
)

log = logging.getLogger(__name__)

FOLDER = f"{app_files.ROOT}/Expenses"
RECEIPT_MAX_BYTES = 10 * 1024 * 1024
RECEIPTS_PER_EXPENSE = 5
# Served inline (F7's preview rules); nothing else is accepted as a receipt.
RECEIPT_TYPES = (
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
)
DEFAULT_CATEGORIES = ("Événements", "Matériel", "Autres")
# Approved and paid amounts count against the budget.
COMMITTED = ("approved",)
SPENT = ("paid",)
# An upload whose row isn't committed yet is spared by the file reconcile.
UPLOAD_GRACE = timedelta(hours=1)


def is_finance(user) -> bool:
    return any(r.name in FINANCE_ROLES for r in user.roles)


def link(expense_id: int) -> str:
    return f"/budget?expense={expense_id}"


def folder_of(expense: Expense) -> str:
    return f"{FOLDER}/{expense.fiscal_year}/{expense.id}"


def clean_filename(name: str | None) -> str:
    """A display name: no path, no control characters, at most 255 characters."""
    base = posixpath.basename((name or "").replace("\\", "/"))
    base = "".join(c for c in base if unicodedata.category(c)[0] != "C").strip()
    return (base or "justificatif")[:255]


def full_name(user: User) -> str:
    return f"{user.firstname} {user.name}"[:255]


async def seed_categories(session: AsyncSession) -> None:
    """The default categories, once, when there are none at all."""
    if await session.scalar(select(func.count()).select_from(ExpenseCategory)):
        return
    session.add_all([ExpenseCategory(name=n) for n in DEFAULT_CATEGORIES])
    try:
        await session.commit()
    except Exception:
        # Another replica seeded them first.
        await session.rollback()


async def finance_ids(session: AsyncSession) -> list[int]:
    """Who hears about new requests: the treasurers, or the admins when the
    association has no treasurer yet."""
    for role in (ROLE_TREASURER, ROLE_ADMIN):
        ids = list(
            (
                await session.execute(
                    select(User.id).where(User.roles.any(Role.name == role))
                )
            ).scalars()
        )
        if ids:
            return ids
    return []


# ---------------------------------------------------------------------------
# Budgets
# ---------------------------------------------------------------------------


@dataclass
class Line:
    allocated: int = 0
    committed: int = 0
    spent: int = 0

    @property
    def remaining(self) -> int:
        return self.allocated - self.committed - self.spent


@dataclass
class Summary:
    fiscal_year: int
    # Category id → its figures; every category with a budget or an expense
    # that year, and every category that isn't archived.
    lines: dict[int, Line] = field(default_factory=dict)

    @property
    def total(self) -> Line:
        t = Line()
        for line in self.lines.values():
            t.allocated += line.allocated
            t.committed += line.committed
            t.spent += line.spent
        return t


async def summary(session: AsyncSession, fiscal_year: int) -> Summary:
    out = Summary(fiscal_year)
    for (cat_id,) in (
        await session.execute(
            select(ExpenseCategory.id).where(ExpenseCategory.archived.is_(False))
        )
    ).all():
        out.lines[cat_id] = Line()
    for cat_id, allocated in (
        await session.execute(
            select(Budget.category_id, Budget.allocated_cents).where(
                Budget.fiscal_year == fiscal_year
            )
        )
    ).all():
        out.lines.setdefault(cat_id, Line()).allocated = allocated
    rows = await session.execute(
        select(
            Expense.category_id,
            func.sum(
                case((Expense.status.in_(COMMITTED), Expense.amount_cents), else_=0)
            ),
            func.sum(case((Expense.status.in_(SPENT), Expense.amount_cents), else_=0)),
        )
        .where(
            Expense.fiscal_year == fiscal_year,
            Expense.status.in_(COMMITTED + SPENT),
        )
        .group_by(Expense.category_id)
    )
    for cat_id, committed, spent in rows.all():
        line = out.lines.setdefault(cat_id, Line())
        line.committed, line.spent = int(committed or 0), int(spent or 0)
    return out


async def remaining_before(session: AsyncSession, expense: Expense) -> int:
    """What is left in the expense's category and year, without this expense."""
    allocated = await session.scalar(
        select(Budget.allocated_cents).where(
            Budget.category_id == expense.category_id,
            Budget.fiscal_year == expense.fiscal_year,
        )
    )
    used = await session.scalar(
        select(func.coalesce(func.sum(Expense.amount_cents), 0)).where(
            Expense.category_id == expense.category_id,
            Expense.fiscal_year == expense.fiscal_year,
            Expense.status.in_(COMMITTED + SPENT),
            Expense.id != expense.id,
        )
    )
    return (allocated or 0) - int(used or 0)


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


async def remove_files(paths: list[str]) -> None:
    """Best-effort, after the commit: the daily reconcile removes what fails."""
    for path in paths:
        try:
            await app_files.remove(path)
        except Exception:
            log.warning("Could not remove a receipt file", exc_info=True)


async def _drop_expenses(session: AsyncSession, *where) -> tuple[int, list[str]]:
    """Delete the matching expenses and their receipts, without committing.
    Returns how many, and their files to remove once committed."""
    ids = list((await session.execute(select(Expense.id).where(*where))).scalars())
    if not ids:
        return 0, []
    paths = list(
        (
            await session.execute(
                select(ExpenseReceipt.nc_path).where(ExpenseReceipt.expense_id.in_(ids))
            )
        ).scalars()
    )
    # Explicit: SQLite, in tests, ignores ON DELETE CASCADE.
    await session.execute(
        delete(ExpenseReceipt).where(ExpenseReceipt.expense_id.in_(ids))
    )
    await session.execute(delete(Expense).where(Expense.id.in_(ids)))
    return len(ids), paths


async def reconcile_files(session: AsyncSession) -> int:
    """Remove receipt files no row references: deletes that failed, and the
    receipts of requests deleted with an erased account. Returns 0 (one pass a
    day is enough)."""
    stray = []
    for year_folder in await app_files.folders(FOLDER):
        for folder in await app_files.folders(year_folder):
            name = posixpath.basename(folder)
            if not name.isdigit() or await session.get(Expense, int(name)) is None:
                stray.append(folder)
                continue
            known = set(
                (
                    await session.execute(
                        select(ExpenseReceipt.nc_path).where(
                            ExpenseReceipt.expense_id == int(name)
                        )
                    )
                ).scalars()
            )
            stray += await app_files.orphans(folder, known, UPLOAD_GRACE)
    await remove_files(stray)
    return 0


# ---------------------------------------------------------------------------
# Retention
# ---------------------------------------------------------------------------


async def purge_closed_requests(session: AsyncSession, months: int, now=None) -> int:
    """Rejected and canceled requests, `months` (30 days each) after the decision."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    count, paths = await _drop_expenses(
        session,
        Expense.status.in_(("rejected", "canceled")),
        Expense.decided_at < cutoff,
    )
    await session.commit()
    await remove_files(paths)
    return count


async def purge_accounting_records(
    session: AsyncSession, years: int, current_year: int
) -> int:
    """Paid expenses whose fiscal year ended more than `years` years ago."""
    count, paths = await _drop_expenses(
        session,
        Expense.status == "paid",
        Expense.fiscal_year < current_year - years,
    )
    await session.commit()
    await remove_files(paths)
    return count


@poller("purge_closed_expense_requests", every=timedelta(days=1))
async def _purge_closed_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    months = (await load_settings(session)).expense_request_retention_months
    return await purge_closed_requests(session, months)


@poller("purge_expense_accounting_records", every=timedelta(days=1))
async def _purge_accounting_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    years = (await load_settings(session)).accounting_retention_years
    return await purge_accounting_records(
        session, years, await current_fiscal_year(session)
    )


@poller("reconcile_expense_files", every=timedelta(days=1))
async def _reconcile_files_daily(session: AsyncSession) -> int:
    return await reconcile_files(session)


# ---------------------------------------------------------------------------
# GDPR: export and erasure
# ---------------------------------------------------------------------------


@export_section("expenses")
async def _export_expenses(session: AsyncSession, user) -> list[dict]:
    """The user's requests, their decisions and receipt file names. Who decided
    is left out: another person's identifier."""
    rows = (
        (
            await session.execute(
                select(Expense)
                .where(Expense.requester_id == user.id)
                .order_by(Expense.created_at, Expense.id)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "kind": e.kind,
            "status": e.status,
            "category": e.category.name,
            "title": e.title,
            "reason": e.reason,
            "amount_cents": e.amount_cents,
            "spent_on": e.spent_on.isoformat() if e.spent_on else None,
            "event_id": e.event_id,
            "fiscal_year": e.fiscal_year,
            "created_at": e.created_at.isoformat(),
            "decided_at": e.decided_at.isoformat() if e.decided_at else None,
            "decision_note": e.decision_note,
            "paid_at": e.paid_at.isoformat() if e.paid_at else None,
            "payment_reference": e.payment_reference,
            "beneficiary_name": e.beneficiary_name,
            "receipts": [r.filename for r in e.receipts],
        }
        for e in rows
    ]


@erasure_step("expenses")
async def _erase_expenses(session: AsyncSession, user) -> None:
    """Requests not yet approved go, with their receipts (the daily reconcile
    removes the files). Approved and paid ones are the association's
    commitments and accounting records: they stay, detached from the account,
    and a reimbursement keeps only the name of who is owed or was paid, as the
    law requires."""
    await _drop_expenses(
        session,
        Expense.requester_id == user.id,
        Expense.status.in_(("pending", "rejected", "canceled")),
    )
    await session.execute(
        update(Expense)
        .where(
            Expense.requester_id == user.id,
            Expense.kind == "reimbursement",
            Expense.beneficiary_name.is_(None),
        )
        .values(beneficiary_name=full_name(user))
    )
    await session.execute(
        update(Expense).where(Expense.requester_id == user.id).values(requester_id=None)
    )
    await session.execute(
        update(Expense).where(Expense.decided_by == user.id).values(decided_by=None)
    )
    await session.execute(
        update(ExpenseReceipt)
        .where(ExpenseReceipt.uploaded_by == user.id)
        .values(uploaded_by=None)
    )
