"""Inventory and loans (F13): stock, availability, low-stock alerts, loans.

Every account reads the items and their availability, never who borrowed what;
`INVENTORY_MANAGERS` manage items, stock and loans. Owned `quantity` changes only
through a movement, under a row lock on the item, and never below what is
reserved or out on loan. Availability (`quantity` − reserved − out) is computed
from the loans. Loans aren't movements: lending doesn't change what is owned;
what doesn't come back becomes a `loss` movement.

A low-stock alert goes out once when availability falls to the threshold or
below, to the item's responsible person or else every manager, and re-arms once
it is above the threshold again.
"""

import logging
from datetime import date, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.notifications import notify_many
from app.core.roles import INVENTORY_MANAGERS
from app.core.worker import poller, utcnow
from app.db.models import (
    InventoryItem,
    InventoryLoan,
    InventoryMovement,
    Role,
    User,
)

log = logging.getLogger(__name__)

HOLDING = ("approved", "out")  # loans that take stock out of what is available
OPEN = ("requested", "approved", "out")
CLOSED = ("rejected", "canceled", "returned", "lost")
PHOTO_MAX_BYTES = 10 * 1024 * 1024


class InventoryError(ValueError):
    """Refused by the rules: 422, or 409 for `InventoryConflict`."""


class InventoryConflict(InventoryError):
    pass


_ITEM_COLUMNS = [c.key for c in InventoryItem.__table__.columns]


def is_manager(user) -> bool:
    return any(r.name in INVENTORY_MANAGERS for r in user.roles)


def item_link(item_id: int) -> str:
    return f"/inventory?item={item_id}"


def loan_link(loan_id: int) -> str:
    return f"/inventory?loan={loan_id}"


def held_q(*statuses: str):
    """Per item, the quantity in loans of `statuses`, as a correlated subquery."""
    return (
        select(func.coalesce(func.sum(InventoryLoan.quantity), 0))
        .where(
            InventoryLoan.item_id == InventoryItem.id,
            InventoryLoan.status.in_(statuses),
        )
        .correlate(InventoryItem)
        .scalar_subquery()
    )


def available_expr():
    return InventoryItem.quantity - held_q(*HOLDING)


async def held(session: AsyncSession, item_id: int, *statuses: str) -> int:
    return int(
        await session.scalar(
            select(func.coalesce(func.sum(InventoryLoan.quantity), 0)).where(
                InventoryLoan.item_id == item_id, InventoryLoan.status.in_(statuses)
            )
        )
        or 0
    )


async def available(session: AsyncSession, item: InventoryItem) -> int:
    return item.quantity - await held(session, item.id, *HOLDING)


async def locked_item(session: AsyncSession, item_id: int) -> InventoryItem | None:
    """The item, its row locked until the commit (MariaDB; SQLite has none), so
    two approvals or movements can't both take the last unit."""
    # Lock by ID, then refresh only the item's own columns: re-reading the row
    # with populate_existing would also reset the eagerly loaded `responsible`,
    # who may be the caller, and with them the roles the request has loaded.
    if (
        await session.scalar(
            select(InventoryItem.id)
            .where(InventoryItem.id == item_id)
            .with_for_update()
        )
        is None
    ):
        return None
    item = await session.get(InventoryItem, item_id)
    await session.refresh(item, _ITEM_COLUMNS)
    return item


async def manager_ids(session: AsyncSession) -> list[int]:
    return list(
        (
            await session.execute(
                select(User.id).where(User.roles.any(Role.name.in_(INVENTORY_MANAGERS)))
            )
        ).scalars()
    )


async def people_for(session: AsyncSession, item: InventoryItem) -> list[int]:
    """Who hears about an item: its responsible person, or every manager."""
    if item.responsible_id is not None:
        return [item.responsible_id]
    return await manager_ids(session)


async def check_low_stock(session: AsyncSession, item: InventoryItem) -> bool:
    """Arm or re-arm the item's alert. Doesn't commit. Returns whether an alert
    is due, to send with `send_low_stock()` after the commit."""
    if item.low_stock_threshold is None:
        item.low_stock_alerted = False
        return False
    low = await available(session, item) <= item.low_stock_threshold
    if low and not item.low_stock_alerted:
        item.low_stock_alerted = True
        return True
    if not low and item.low_stock_alerted:
        item.low_stock_alerted = False
    return False


async def send_low_stock(session: AsyncSession, item_id: int, name: str) -> None:
    item = await session.get(InventoryItem, item_id)
    if item is None:
        return
    await notify_many(
        session,
        await people_for(session, item),
        f"Stock bas : {name}",
        link=item_link(item_id),
    )


async def apply_movement(
    session: AsyncSession,
    item: InventoryItem,
    *,
    delta: int,
    reason: str,
    user_id: int | None,
    note: str | None = None,
    event_id: int | None = None,
    expense_id: int | None = None,
    excluding_loan: int | None = None,
) -> InventoryMovement:
    """Change what is owned, on a locked item. Doesn't commit. Refuses to go
    below what is reserved or out (ignoring `excluding_loan`, which is closing)."""
    if delta == 0:
        raise InventoryError("A movement changes the quantity")
    if reason == "purchase" and delta < 0 or reason in ("use", "loss") and delta > 0:
        raise InventoryError(f"A {reason} can't go that way")
    taken = await session.scalar(
        select(func.coalesce(func.sum(InventoryLoan.quantity), 0)).where(
            InventoryLoan.item_id == item.id,
            InventoryLoan.status.in_(HOLDING),
            InventoryLoan.id != (excluding_loan or 0),
        )
    )
    if item.quantity + delta < int(taken or 0):
        raise InventoryConflict(
            f"Only {item.quantity - int(taken or 0)} {item.unit} aren't reserved or on loan"
        )
    item.quantity += delta
    movement = InventoryMovement(
        item_id=item.id,
        user_id=user_id,
        delta=delta,
        reason=reason,
        note=note,
        event_id=event_id,
        expense_id=expense_id,
    )
    session.add(movement)
    return movement


async def move_stock(
    session: AsyncSession,
    item: InventoryItem,
    *,
    quantity: int,
    location: str,
    user_id: int,
) -> InventoryItem:
    """Move units, not reserved or out, to another place. Doesn't commit.

    Moving all of an item moves the item itself. Part of it goes to the item of
    the same name, kind and unit already there, or else to a new copy of this
    one (photo aside), each side recording a `move`. Returns the item that
    holds the moved units."""
    if location == item.location:
        raise InventoryError("It is already there")
    taken = await held(session, item.id, *HOLDING)
    if quantity > item.quantity - taken:
        raise InventoryConflict(
            f"Only {item.quantity - taken} {item.unit} aren't reserved or on loan"
        )
    if quantity == item.quantity:
        item.location = location
        return item

    target_id = await session.scalar(
        select(InventoryItem.id)
        .where(
            func.lower(InventoryItem.name) == item.name.lower(),
            InventoryItem.kind == item.kind,
            InventoryItem.unit == item.unit,
            InventoryItem.location == location,
            InventoryItem.archived.is_(False),
            InventoryItem.id != item.id,
        )
        .order_by(InventoryItem.id)
        .limit(1)
    )
    if target_id is not None:
        target = await locked_item(session, target_id)
    else:
        target = InventoryItem(
            name=item.name,
            description=item.description,
            kind=item.kind,
            location=location,
            unit=item.unit,
            quantity=0,
            low_stock_threshold=item.low_stock_threshold,
            loanable=item.loanable,
            responsible_id=item.responsible_id,
            archived=False,
        )
        session.add(target)
        await session.flush()
    here = item.location or "sans emplacement"
    await apply_movement(
        session, item, delta=-quantity, reason="move", user_id=user_id,
        note=f"Vers {location}",
    )
    await apply_movement(
        session, target, delta=quantity, reason="move", user_id=user_id,
        note=f"Depuis {here}",
    )
    return target


def close(loan: InventoryLoan, status: str) -> None:
    """End a loan. One whose borrower's account is gone loses its name now;
    someone without an account keeps theirs for the retention period."""
    loan.status, loan.closed_at = status, utcnow()
    if loan.borrower_erased and status in CLOSED:
        loan.borrower_name = None


# ---------------------------------------------------------------------------
# Worker: reminders and retention
# ---------------------------------------------------------------------------


async def remind_loans(session: AsyncSession, today: date | None = None) -> int:
    """The day before a loan is due, its borrower is reminded; once it is overdue,
    the borrower and the item's responsible person (or the managers) are told.
    Each once per loan."""
    today = today or utcnow().date()
    now = utcnow()
    due = (
        (
            await session.execute(
                select(InventoryLoan).where(
                    InventoryLoan.status == "out",
                    InventoryLoan.due_at == today + timedelta(days=1),
                    InventoryLoan.reminded_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    late = (
        (
            await session.execute(
                select(InventoryLoan).where(
                    InventoryLoan.status == "out",
                    InventoryLoan.due_at < today,
                    InventoryLoan.overdue_notified_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    plan = []
    for loan in due:
        loan.reminded_at = now
        plan.append(
            ([loan.borrower_id], f"À rendre demain : {loan.item.name}", loan.id)
        )
    for loan in late:
        loan.overdue_notified_at = now
        plan.append(([loan.borrower_id], f"Prêt en retard : {loan.item.name}", loan.id))
        plan.append(
            (
                await people_for(session, loan.item),
                f"Prêt en retard : {loan.item.name} (prêt n° {loan.id})",
                loan.id,
            )
        )
    await session.commit()
    for ids, text, loan_id in plan:
        ids = [i for i in ids if i is not None]
        if ids:
            await notify_many(session, ids, text, link=loan_link(loan_id))
    return 0  # once a day is enough


async def detach_old_borrowers(session: AsyncSession, months: int, now=None) -> int:
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    result = await session.execute(
        update(InventoryLoan)
        .where(
            InventoryLoan.status.in_(CLOSED),
            InventoryLoan.closed_at < cutoff,
            (InventoryLoan.borrower_id.is_not(None))
            | (InventoryLoan.borrower_name.is_not(None)),
        )
        .values(borrower_id=None, borrower_name=None)
    )
    await session.commit()
    return result.rowcount or 0


async def detach_old_movement_authors(
    session: AsyncSession, months: int, now=None
) -> int:
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    result = await session.execute(
        update(InventoryMovement)
        .where(
            InventoryMovement.created_at < cutoff,
            InventoryMovement.user_id.is_not(None),
        )
        .values(user_id=None)
    )
    await session.commit()
    return result.rowcount or 0


@poller("remind_inventory_loans", every=timedelta(days=1))
async def _remind_daily(session: AsyncSession) -> int:
    return await remind_loans(session)


@poller("purge_inventory_people", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    return await detach_old_borrowers(
        session, s.loan_retention_months
    ) + await detach_old_movement_authors(
        session, s.inventory_movement_author_retention_months
    )


# ---------------------------------------------------------------------------
# GDPR: export and erasure
# ---------------------------------------------------------------------------


def _iso(v):
    return v.isoformat() if v is not None else None


@export_section("inventory")
async def _export_inventory(session: AsyncSession, user) -> dict:
    """The user's loans and the movements they recorded. Who decided is left out."""
    loans = (
        await session.execute(
            select(InventoryLoan)
            .where(InventoryLoan.borrower_id == user.id)
            .order_by(InventoryLoan.requested_at, InventoryLoan.id)
        )
    ).scalars()
    movements = (
        await session.execute(
            select(InventoryMovement)
            .where(InventoryMovement.user_id == user.id)
            .order_by(InventoryMovement.created_at, InventoryMovement.id)
        )
    ).scalars()
    return {
        "loans": [
            {
                "item": loan.item.name,
                "quantity": loan.quantity,
                "status": loan.status,
                "from_date": _iso(loan.from_date),
                "due_at": _iso(loan.due_at),
                "event_id": loan.event_id,
                "requested_at": _iso(loan.requested_at),
                "decided_at": _iso(loan.decided_at),
                "decision_note": loan.decision_note,
                "handed_out_at": _iso(loan.handed_out_at),
                "returned_at": _iso(loan.returned_at),
                "returned_quantity": loan.returned_quantity,
                "condition_note": loan.condition_note,
            }
            for loan in loans
        ],
        "movements_recorded": [
            {
                "item_id": m.item_id,
                "delta": m.delta,
                "reason": m.reason,
                "note": m.note,
                "at": _iso(m.created_at),
            }
            for m in movements
        ],
    }


@erasure_step("inventory")
async def _erase_inventory(session: AsyncSession, user: User) -> None:
    """Closed loans lose their borrower at once, and requests are withdrawn.
    Approved and out loans keep the borrower's name until they close: the
    association has a claim to its equipment (art. 17(3)(e))."""
    uid = user.id
    await session.execute(
        update(InventoryLoan)
        .where(InventoryLoan.borrower_id == uid, InventoryLoan.status == "requested")
        .values(status="canceled", closed_at=utcnow())
    )
    await session.execute(
        update(InventoryLoan)
        .where(InventoryLoan.borrower_id == uid, InventoryLoan.status.in_(CLOSED))
        .values(borrower_id=None, borrower_name=None)
    )
    await session.execute(
        update(InventoryLoan)
        .where(InventoryLoan.borrower_id == uid)
        .values(
            borrower_id=None,
            borrower_name=f"{user.firstname} {user.name}"[:255],
            borrower_erased=True,
        )
    )
    for column in (InventoryLoan.decided_by, InventoryLoan.handed_out_by):
        await session.execute(
            update(InventoryLoan).where(column == uid).values({column.key: None})
        )
    await session.execute(
        update(InventoryMovement)
        .where(InventoryMovement.user_id == uid)
        .values(user_id=None)
    )
    await session.execute(
        update(InventoryItem)
        .where(InventoryItem.responsible_id == uid)
        .values(responsible_id=None)
    )
