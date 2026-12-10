"""Inventory and loans (F13).

Every account reads the items and their availability and asks for loans; staff,
`communication`, treasurers and admins manage items, stock and loans. Members
never see who borrowed what. The rules are in `core/inventory.py`.
"""

import asyncio
import logging
from datetime import date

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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core import inventory as rules
from app.core.dependencies import get_current_user, require_roles
from app.core.images import InvalidImage, reencode
from app.core.notifications import notify_many
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import INVENTORY_MANAGERS
from app.core.worker import utcnow
from app.db.database import get_session
from app.db.models import (
    Event,
    Expense,
    InventoryItem,
    InventoryLoan,
    InventoryMovement,
    User,
)
from app.schemas.classes import Page
from app.schemas.inventory import (
    DecisionIn,
    ItemIn,
    ItemOut,
    ItemUpdate,
    Kind,
    LoanIn,
    LoanOut,
    LoanStatus,
    MovementIn,
    MoveIn,
    MovementOut,
    ReturnIn,
)
from app.schemas.members import MemberCard

log = logging.getLogger(__name__)

manager = require_roles(*INVENTORY_MANAGERS)
router = APIRouter(
    prefix="/inventory", tags=["inventory"], dependencies=[Depends(get_current_user)]
)

FOLDER = f"{app_files.ROOT}/Inventory"
RECENT_MOVEMENTS = 20


def _card(user: User | None) -> MemberCard | None:
    return MemberCard.model_validate(user) if user is not None else None


def _error(e: rules.InventoryError) -> HTTPException:
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(e, rules.InventoryConflict)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(code, detail=str(e))


async def _item_out(
    session: AsyncSession, item: InventoryItem, user: User, with_movements=False
) -> ItemOut:
    available = await rules.available(session, item)
    movements = None
    if with_movements and rules.is_manager(user):
        rows = (
            await session.execute(
                select(InventoryMovement)
                .where(InventoryMovement.item_id == item.id)
                .order_by(
                    InventoryMovement.created_at.desc(), InventoryMovement.id.desc()
                )
                .limit(RECENT_MOVEMENTS)
            )
        ).scalars()
        movements = [
            MovementOut(
                id=m.id,
                delta=m.delta,
                reason=m.reason,
                note=m.note,
                event_id=m.event_id,
                expense_id=m.expense_id,
                created_at=m.created_at,
                user=_card(m.user),
            )
            for m in rows
        ]
    return ItemOut(
        id=item.id,
        name=item.name,
        description=item.description,
        kind=item.kind,
        location=item.location,
        unit=item.unit,
        quantity=item.quantity,
        available=available,
        low_stock_threshold=item.low_stock_threshold,
        low_stock=item.low_stock_threshold is not None
        and available <= item.low_stock_threshold,
        loanable=item.loanable,
        responsible=_card(item.responsible),
        has_photo=item.photo_path is not None,
        archived=item.archived,
        created_at=item.created_at,
        updated_at=item.updated_at,
        movements=movements,
    )


def _loan_out(loan: InventoryLoan, user: User) -> LoanOut:
    mine = loan.borrower_id == user.id
    sees_borrower = mine or rules.is_manager(user)
    return LoanOut(
        id=loan.id,
        item_id=loan.item_id,
        item_name=loan.item.name,
        quantity=loan.quantity,
        status=loan.status,
        from_date=loan.from_date,
        due_at=loan.due_at,
        event_id=loan.event_id,
        requested_at=loan.requested_at,
        decided_at=loan.decided_at,
        decision_note=loan.decision_note,
        handed_out_at=loan.handed_out_at,
        returned_at=loan.returned_at,
        returned_quantity=loan.returned_quantity,
        condition_note=loan.condition_note,
        overdue=loan.status == "out" and loan.due_at < date.today(),
        borrower=_card(loan.borrower) if sees_borrower else None,
        borrower_name=loan.borrower_name if sees_borrower else None,
        is_mine=mine,
    )


async def _item(session: AsyncSession, item_id: int) -> InventoryItem:
    item = await session.get(InventoryItem, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Item not found")
    return item


async def _check_user(session: AsyncSession, user_id: int | None) -> None:
    if user_id is not None and await session.get(User, user_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown member"
        )


async def _check_event(session: AsyncSession, event_id: int | None) -> None:
    if event_id is not None and await session.get(Event, event_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown event"
        )


async def _commit_and_alert(session: AsyncSession, item: InventoryItem) -> None:
    """Commit, then send the low-stock alert if this change crossed the threshold."""
    alert = await rules.check_low_stock(session, item)
    item_id, name = item.id, item.name
    await session.commit()
    if alert:
        await rules.send_low_stock(session, item_id, name)


# ---------------------------------------------------------------------------
# Loans (before /{item_id}, whose pattern would also match "loan")
# ---------------------------------------------------------------------------


@router.get(
    "/loan/",
    response_model=Page[LoanOut],
    summary="Loans: my own, or every one for managers",
)
async def list_loans(
    status_: LoanStatus | None = Query(None, alias="status"),
    mine: bool = False,
    overdue: bool = False,
    item_id: int | None = None,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = select(InventoryLoan).order_by(
        InventoryLoan.requested_at.desc(), InventoryLoan.id.desc()
    )
    if mine or not rules.is_manager(current_user):
        stmt = stmt.where(InventoryLoan.borrower_id == current_user.id)
    if status_ is not None:
        stmt = stmt.where(InventoryLoan.status == status_)
    if overdue:
        stmt = stmt.where(
            InventoryLoan.status == "out", InventoryLoan.due_at < date.today()
        )
    if item_id is not None:
        stmt = stmt.where(InventoryLoan.item_id == item_id)
    return await paginate(
        session,
        stmt,
        limit,
        offset,
        transform=lambda loan: _loan_out(loan, current_user),
    )


async def _loan(session: AsyncSession, loan_id: int, user: User) -> InventoryLoan:
    loan = await session.get(InventoryLoan, loan_id)
    if loan is None or not (loan.borrower_id == user.id or rules.is_manager(user)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Loan not found")
    return loan


def _expect(loan: InventoryLoan, *statuses: str) -> None:
    if loan.status not in statuses:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"The loan is {loan.status}"
        )


async def _tell_borrower(session, loan: InventoryLoan, text: str, by: User) -> None:
    if loan.borrower_id is not None and loan.borrower_id != by.id:
        await notify_many(
            session, [loan.borrower_id], text, by.id, link=rules.loan_link(loan.id)
        )


@router.get("/loan/{loan_id}", response_model=LoanOut, summary="One loan")
async def get_loan(
    loan_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return _loan_out(await _loan(session, loan_id, current_user), current_user)


@router.post(
    "/loan/{loan_id}/approve",
    response_model=LoanOut,
    summary="Approve a loan request, reserving the quantity (managers)",
)
async def approve_loan(
    loan_id: int,
    body: DecisionIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    loan = await _loan(session, loan_id, current_user)
    _expect(loan, "requested")
    item = await rules.locked_item(session, loan.item_id)
    if await rules.available(session, item) < loan.quantity:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Not enough available")
    loan.status, loan.decided_by, loan.decided_at = (
        "approved",
        current_user.id,
        utcnow(),
    )
    loan.decision_note = body.decision_note
    await _commit_and_alert(session, item)
    log.info("User %d approved loan %d", current_user.id, loan.id)
    await _tell_borrower(session, loan, f"Prêt accepté : {item.name}", current_user)
    return _loan_out(loan, current_user)


@router.post(
    "/loan/{loan_id}/reject",
    response_model=LoanOut,
    summary="Reject a loan request, saying why (managers)",
)
async def reject_loan(
    loan_id: int,
    body: DecisionIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    loan = await _loan(session, loan_id, current_user)
    _expect(loan, "requested")
    if not body.decision_note:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Say why in decision_note"
        )
    rules.close(loan, "rejected")
    loan.decided_by, loan.decided_at = current_user.id, utcnow()
    loan.decision_note = body.decision_note
    await session.commit()
    log.info("User %d rejected loan %d", current_user.id, loan.id)
    await _tell_borrower(session, loan, f"Prêt refusé : {loan.item.name}", current_user)
    return _loan_out(loan, current_user)


@router.post(
    "/loan/{loan_id}/handout",
    response_model=LoanOut,
    summary="Hand an approved loan out (managers)",
)
async def hand_out(
    loan_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    loan = await _loan(session, loan_id, current_user)
    _expect(loan, "approved")
    loan.status, loan.handed_out_at, loan.handed_out_by = (
        "out",
        utcnow(),
        current_user.id,
    )
    await session.commit()
    log.info("User %d handed out loan %d", current_user.id, loan.id)
    return _loan_out(loan, current_user)


@router.post(
    "/loan/{loan_id}/return",
    response_model=LoanOut,
    summary="Record a return; what is missing is recorded lost (managers)",
)
async def return_loan(
    loan_id: int,
    body: ReturnIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    loan = await _loan(session, loan_id, current_user)
    _expect(loan, "out")
    back = loan.quantity if body.returned_quantity is None else body.returned_quantity
    if back > loan.quantity:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="More than was lent"
        )
    item = await rules.locked_item(session, loan.item_id)
    missing = loan.quantity - back
    if missing:
        await rules.apply_movement(
            session,
            item,
            delta=-missing,
            reason="loss",
            user_id=current_user.id,
            note=f"Non rendu (prêt n° {loan.id})",
            excluding_loan=loan.id,
        )
    loan.returned_at, loan.returned_quantity = utcnow(), back
    loan.condition_note = body.condition_note
    rules.close(loan, "returned" if back else "lost")
    await _commit_and_alert(session, item)
    log.info("User %d recorded the return of loan %d", current_user.id, loan.id)
    return _loan_out(loan, current_user)


@router.post(
    "/loan/{loan_id}/cancel",
    response_model=LoanOut,
    summary="Withdraw my loan request while it is requested or approved",
)
async def cancel_loan(
    loan_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    loan = await _loan(session, loan_id, current_user)
    if loan.borrower_id != current_user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only the borrower cancels a request"
        )
    _expect(loan, "requested", "approved")
    item = await rules.locked_item(session, loan.item_id)
    rules.close(loan, "canceled")
    await _commit_and_alert(session, item)
    return _loan_out(loan, current_user)


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------


@router.get("/", response_model=Page[ItemOut], summary="Items and what is available")
async def list_items(
    q: str | None = Query(None, max_length=100, description="In the name"),
    kind: Kind | None = None,
    location: str | None = Query(None, max_length=200),
    low_stock: bool = False,
    loanable: bool | None = None,
    archived: bool = False,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(InventoryItem)
        .where(InventoryItem.archived.is_(archived))
        .order_by(InventoryItem.name, InventoryItem.id)
    )
    if q:
        stmt = stmt.where(InventoryItem.name.ilike(f"%{q.strip()}%"))
    if kind is not None:
        stmt = stmt.where(InventoryItem.kind == kind)
    if location:
        stmt = stmt.where(InventoryItem.location == location)
    if loanable is not None:
        stmt = stmt.where(InventoryItem.loanable.is_(loanable))
    if low_stock:
        stmt = stmt.where(
            InventoryItem.low_stock_threshold.is_not(None),
            rules.available_expr() <= InventoryItem.low_stock_threshold,
        )
    page = await paginate(session, stmt, limit, offset)
    page["items"] = [await _item_out(session, i, current_user) for i in page["items"]]
    return page


@router.post(
    "/",
    response_model=ItemOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add an item, with its starting stock (managers)",
)
async def create_item(
    body: ItemIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    await _check_user(session, body.responsible_id)
    data = body.model_dump(exclude={"quantity", "loanable"})
    loanable = body.loanable if body.loanable is not None else body.kind == "equipment"
    if loanable and body.kind == "consumable":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Consumables can't be lent"
        )
    item = InventoryItem(**data, quantity=0, loanable=loanable, archived=False)
    session.add(item)
    await session.flush()
    if body.quantity:
        await rules.apply_movement(
            session,
            item,
            delta=body.quantity,
            reason="adjustment",
            user_id=current_user.id,
            note="Stock initial",
        )
    await _commit_and_alert(session, item)
    log.info("User %d added inventory item %d", current_user.id, item.id)
    await session.refresh(item)
    return await _item_out(session, item, current_user, with_movements=True)


@router.get(
    "/{item_id}", response_model=ItemOut, summary="One item; its movements for managers"
)
async def get_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return await _item_out(
        session, await _item(session, item_id), current_user, with_movements=True
    )


@router.put("/{item_id}", response_model=ItemOut, summary="Edit an item (managers)")
async def update_item(
    item_id: int,
    body: ItemUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    item = await _item(session, item_id)
    changes = body.model_dump(exclude_unset=True)
    await _check_user(session, changes.get("responsible_id"))
    for key, value in changes.items():
        setattr(item, key, value)
    if item.kind == "consumable" and item.loanable:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Consumables can't be lent"
        )
    await _commit_and_alert(session, item)
    await session.refresh(item)
    return await _item_out(session, item, current_user, with_movements=True)


@router.post(
    "/{item_id}/archive", response_model=ItemOut, summary="Archive an item (managers)"
)
async def archive_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    item = await _item(session, item_id)
    if await rules.held(session, item.id, *rules.HOLDING):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Some of it is reserved or on loan"
        )
    item.archived = True
    await session.commit()
    await session.refresh(item)
    return await _item_out(session, item, current_user)


@router.post(
    "/{item_id}/movement",
    response_model=ItemOut,
    status_code=status.HTTP_201_CREATED,
    summary="Record a purchase, a use, a loss or an adjustment (managers)",
)
async def add_movement(
    item_id: int,
    body: MovementIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    await _item(session, item_id)
    await _check_event(session, body.event_id)
    if body.expense_id is not None:
        expense = await session.get(Expense, body.expense_id)
        if expense is None or expense.status != "paid" or body.reason != "purchase":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Only a purchase links to a paid expense",
            )
    item = await rules.locked_item(session, item_id)
    try:
        await rules.apply_movement(
            session, item, user_id=current_user.id, **body.model_dump()
        )
    except rules.InventoryError as e:
        await session.rollback()
        raise _error(e)
    await _commit_and_alert(session, item)
    log.info("User %d moved stock of item %d", current_user.id, item_id)
    await session.refresh(item)
    return await _item_out(session, item, current_user, with_movements=True)


@router.delete(
    "/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an item and its history (managers); archive it to keep them",
)
async def delete_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    item = await rules.locked_item(session, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Item not found")
    if await rules.held(session, item.id, *rules.OPEN):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Some loans of it are still open"
        )
    photo = item.photo_path
    await session.delete(item)
    await session.commit()
    if photo:
        try:
            await app_files.remove(photo)
        except Exception:
            log.warning("Could not remove the photo of item %d", item_id)
    log.info("User %d deleted inventory item %d", current_user.id, item_id)


@router.post(
    "/{item_id}/move",
    response_model=ItemOut,
    summary="Move units to another place (managers); returns the item that holds them",
)
async def move_item(
    item_id: int,
    body: MoveIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    await _item(session, item_id)
    item = await rules.locked_item(session, item_id)
    if item.archived:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This item is archived")
    try:
        target = await rules.move_stock(
            session,
            item,
            quantity=body.quantity,
            location=body.location,
            user_id=current_user.id,
        )
    except rules.InventoryError as e:
        await session.rollback()
        raise _error(e)
    # Availability changes on both sides, so do both alerts.
    alert_source = target is not item and await rules.check_low_stock(session, item)
    alert_target = await rules.check_low_stock(session, target)
    ids = (item.id, item.name), (target.id, target.name)
    await session.commit()
    if alert_source:
        await rules.send_low_stock(session, *ids[0])
    if alert_target:
        await rules.send_low_stock(session, *ids[1])
    log.info("User %d moved item %d to item %d", current_user.id, ids[0][0], ids[1][0])
    await session.refresh(target)
    return await _item_out(session, target, current_user, with_movements=True)


@router.post(
    "/{item_id}/loan",
    response_model=LoanOut,
    status_code=status.HTTP_201_CREATED,
    summary="Ask to borrow an item; managers can also lend it at once",
)
async def request_loan(
    item_id: int,
    body: LoanIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    item = await _item(session, item_id)
    if not item.loanable or item.archived:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="This item isn't lent"
        )
    if body.quantity > item.quantity:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="More than the association owns",
        )
    await _check_event(session, body.event_id)
    now = utcnow()
    if body.hand_out_now:
        if not rules.is_manager(current_user):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, detail="Only managers lend without a request"
            )
        if (body.borrower_id is None) == (body.borrower_name is None):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Give either borrower_id or borrower_name",
            )
        await _check_user(session, body.borrower_id)
        item = await rules.locked_item(session, item_id)
        if await rules.available(session, item) < body.quantity:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Not enough available")
        loan = InventoryLoan(
            item_id=item.id,
            borrower_id=body.borrower_id,
            borrower_name=body.borrower_name,
            quantity=body.quantity,
            status="out",
            from_date=body.from_date,
            due_at=body.due_at,
            event_id=body.event_id,
            decided_by=current_user.id,
            decided_at=now,
            handed_out_at=now,
            handed_out_by=current_user.id,
        )
        session.add(loan)
        await session.flush()
        await _commit_and_alert(session, item)
        log.info("User %d lent item %d (loan %d)", current_user.id, item_id, loan.id)
        await session.refresh(loan)
        return _loan_out(loan, current_user)
    if body.borrower_id is not None or body.borrower_name is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A request is for oneself: borrower fields go with hand_out_now",
        )
    loan = InventoryLoan(
        item_id=item.id,
        borrower_id=current_user.id,
        quantity=body.quantity,
        status="requested",
        from_date=body.from_date,
        due_at=body.due_at,
        event_id=body.event_id,
    )
    session.add(loan)
    await session.commit()
    await session.refresh(loan)
    log.info(
        "User %d asked to borrow item %d (loan %d)", current_user.id, item_id, loan.id
    )
    recipients = [
        i for i in await rules.people_for(session, item) if i != current_user.id
    ]
    await notify_many(
        session,
        recipients,
        f"Demande de prêt : {item.name}",
        current_user.id,
        link=rules.loan_link(loan.id),
    )
    return _loan_out(loan, current_user)


# ---------------------------------------------------------------------------
# Photo
# ---------------------------------------------------------------------------


@router.post(
    "/{item_id}/photo",
    response_model=ItemOut,
    summary="Set the item's photo, stripped of its metadata (managers)",
)
async def set_photo(
    item_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(manager),
):
    item = await _item(session, item_id)
    data = await file.read(rules.PHOTO_MAX_BYTES + 1)
    if len(data) > rules.PHOTO_MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="File too large")
    try:
        # In a thread: up to a second of CPU that would hold every other request.
        image = await asyncio.to_thread(reencode, data, rules.PHOTO_MAX_BYTES)
    except InvalidImage:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Not an image"
        )
    old = item.photo_path
    path = f"{FOLDER}/{item.id}/{utcnow().strftime('%Y%m%d%H%M%S%f')}.{image.extension}"
    try:
        await app_files.put(path, image.data)
    except Exception:
        log.warning("Could not store the photo of item %d", item.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
        )
    item.photo_path = path
    await session.commit()
    if old:
        try:
            await app_files.remove(old)
        except Exception:
            log.warning("Could not remove the old photo of item %d", item.id)
    await session.refresh(item)
    return await _item_out(session, item, current_user)


@router.get("/{item_id}/photo", summary="The item's photo")
async def get_photo(
    item_id: int,
    session: AsyncSession = Depends(get_session),
):
    item = await _item(session, item_id)
    if item.photo_path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No photo")
    try:
        data = await app_files.get(item.photo_path)
    except Exception:
        log.warning("Could not read the photo of item %d", item.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
        )
    media = "image/" + {"jpg": "jpeg"}.get(
        item.photo_path.rsplit(".", 1)[-1], item.photo_path.rsplit(".", 1)[-1]
    )
    return Response(
        content=data,
        media_type=media,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, max-age=3600",
        },
    )
