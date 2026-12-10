"""Events: CRUD, self-registration, staff, registrants and check-in (Step 1, E1).

Every member sees an event's counts and its staff, never who registered or
attended. Organisers (the event's staff, its creator, the `staff` role and
admins) see the registrants by name and check them in.
"""

import asyncio
import csv
import io
import logging
from datetime import datetime, timedelta, timezone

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
from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.dependencies import get_current_user, require_admin, require_roles
from app.core import app_files, feed
from app.core import tickets
from app.core import messaging as chat
from app.core.export import export_section
from app.core.images import InvalidImage, reencode
from app.core.notifications import notify, notify_many
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import ROLE_ADMIN, ROLE_STAFF
from app.core.settings import load_settings
from app.core.worker import poller, utcnow
from app.db.database import get_session
from app.db.models import (
    Event,
    EventStats,
    User,
    event_attendances,
    event_registrations,
)
from app.schemas.classes import EventCreate, EventUpdate, Page
from app.schemas.events import EventOut, RegistrantOut
from app.schemas.members import MemberCard

log = logging.getLogger(__name__)

router = APIRouter(prefix="/event", tags=["event"])

PHOTO_FOLDER = f"{app_files.ROOT}/Events"
PHOTO_MAX_BYTES = 10 * 1024 * 1024

EVENT_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, detail="Event not found")


def _event_q():
    return select(Event).options(
        selectinload(Event.registered_users),
        selectinload(Event.staff),
        selectinload(Event.attendees),
    )


def _card(user: User) -> MemberCard:
    return MemberCard(
        id=user.id, firstname=user.firstname, name=user.name, username=user.username
    )


def _to_schema(event: Event, viewer_id: int) -> EventOut:
    # Rows still present, plus what the retention purge folded into the counts.
    kept = event.stats
    registered_count = len(event.registered_users) + (kept.registered if kept else 0)
    attended_count = len(event.attendees) + (kept.attended if kept else 0)
    now = utcnow()
    held = sum(1 for p in event.held_tickets if p.expires_at and p.expires_at > now)
    spots_left = (
        None
        if event.registrations_limits is None
        else max(0, event.registrations_limits - len(event.registered_users) - held)
    )
    return EventOut(
        id=event.id,
        title=event.title,
        description=event.description,
        start_date=event.start_date,
        end_date=event.end_date,
        registrations_limits=event.registrations_limits,
        creator_id=event.creator_id,
        registered_count=registered_count,
        attended_count=attended_count,
        spots_left=spots_left,
        is_full=spots_left == 0,
        photo_version=_photo_version(event),
        price_cents=event.price.amount_cents if event.price else None,
        is_registered=any(u.id == viewer_id for u in event.registered_users),
        is_attending=any(u.id == viewer_id for u in event.attendees),
        is_event_staff=any(u.id == viewer_id for u in event.staff),
        staff=[
            _card(u)
            for u in sorted(event.staff, key=lambda u: (u.name, u.firstname, u.id))
        ],
    )


def _photo_version(event: Event) -> str | None:
    # The file name is its upload time: it changes with each picture.
    if not event.photo_path:
        return None
    return event.photo_path.rsplit("/", 1)[-1].split(".", 1)[0]


async def _remove_photo(path: str, event_id: int) -> None:
    try:
        await app_files.remove(path)
    except Exception:
        log.warning("Could not remove the photo of event %d", event_id)


def _has_role(user: User, *names: str) -> bool:
    return any(r.name in names for r in user.roles)


def _is_organiser(event: Event, user: User) -> bool:
    """The event's staff, its creator, the `staff` role and admins."""
    return (
        _has_role(user, ROLE_STAFF, ROLE_ADMIN)
        or event.creator_id == user.id
        or any(u.id == user.id for u in event.staff)
    )


async def _load(session: AsyncSession, event_id: int) -> Event:
    event = (
        await session.execute(_event_q().where(Event.id == event_id))
    ).scalar_one_or_none()
    if event is None:
        raise EVENT_NOT_FOUND
    return event


async def _organised(session: AsyncSession, event_id: int, user: User) -> Event:
    event = await _load(session, event_id)
    if not _is_organiser(event, user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only the event's organisers can do this"
        )
    return event


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.get("/", response_model=Page[EventOut], summary="List events")
async def list_events(
    upcoming: bool = Query(default=False, description="Only future events"),
    past: bool = Query(default=False, description="Only past events"),
    my_events: bool = Query(
        default=False, description="Only events I am registered for"
    ),
    q: str | None = Query(
        default=None, description="Case-insensitive search in title and description"
    ),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = _event_q()
    now = datetime.now(timezone.utc)
    if upcoming:
        stmt = stmt.where(Event.start_date > now)
    elif past:
        stmt = stmt.where(Event.end_date < now)
    if q:
        term = f"%{q}%"
        stmt = stmt.where(or_(Event.title.ilike(term), Event.description.ilike(term)))
    if my_events:
        # Filter in SQL rather than loading every event and checking in Python —
        # otherwise limit/offset would page over the wrong set.
        stmt = stmt.where(Event.registered_users.any(User.id == current_user.id))
    return await paginate(
        session,
        stmt.order_by(Event.start_date),
        limit,
        offset,
        transform=lambda e: _to_schema(e, current_user.id),
    )


@router.get("/{event_id}", response_model=EventOut, summary="Get a specific event")
async def get_event(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return _to_schema(await _load(session, event_id), current_user.id)


@router.post(
    "/",
    response_model=EventOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an event (admin/staff)",
)
async def create_event(
    body: EventCreate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_roles("admin", "staff")),
):
    event = Event(
        creator_id=current_user.id,
        title=body.title,
        description=body.description,
        start_date=body.start_date,
        end_date=body.end_date,
        registrations_limits=body.registrations_limits,
    )
    session.add(event)
    await session.flush()
    # The feed announces it (F9), in the same transaction.
    entry = feed.add_event_entry(session, event)
    # Its chat (F6), with the admins until people register or join the staff.
    conv = await chat.ensure_event_chat(session, event)
    await chat.reconcile(session, conv)
    await session.commit()
    await feed.publish_to(
        feed.channels_of(entry), "post.created", {"post_id": entry.id}
    )
    result = await session.execute(_event_q().where(Event.id == event.id))
    return _to_schema(result.scalar_one(), current_user.id)


@router.put(
    "/{event_id}",
    response_model=EventOut,
    summary="Update an event (admin/staff or creator)",
)
async def update_event(
    event_id: int,
    body: EventUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await session.execute(_event_q().where(Event.id == event_id))
    event = result.scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )

    is_privileged = any(r.name in ("admin", "staff") for r in current_user.roles)
    if not is_privileged and event.creator_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized"
        )

    for field, value in body.model_dump(exclude_unset=True).items():
        # null clears the description and lifts the limit; the rest are required.
        if value is None and field not in ("description", "registrations_limits"):
            continue
        setattr(event, field, value)

    if event.end_date <= event.start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="end_date must be after start_date",
        )
    conv = await chat.event_chat(session, event.id)
    if conv is not None:
        conv.title = event.title

    await session.commit()
    result = await session.execute(_event_q().where(Event.id == event.id))
    updated = result.scalar_one()

    await notify_many(
        session,
        [u.id for u in updated.registered_users],
        f'The event "{updated.title}" has been updated',
        from_id=current_user.id,
    )
    return _to_schema(updated, current_user.id)


@router.delete(
    "/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an event (admin only)",
)
async def delete_event(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin),
):
    # Eager-loaded so the registrants can be read here — after the delete they
    # are gone, and on an async session a lazy load would raise MissingGreenlet.
    result = await session.execute(_event_q().where(Event.id == event_id))
    event = result.scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    registered_ids = [u.id for u in event.registered_users]
    title = event.title
    # Card tickets are queued for a refund; the payments stay, detached.
    ticket_holders, by_hand = await tickets.cancel_event(session, event.id)
    entries = await feed.entries_for(session, event_id=event.id)
    channels = {e.id: feed.channels_of(e) for e in entries}
    await feed.delete_posts(session, [e.id for e in entries])
    # The chat stays, read-only, without its event (F6).
    await chat.archive_event_chat(session, event.id)

    photo = event.photo_path
    await session.delete(event)
    await session.commit()
    if photo:
        await _remove_photo(photo, event_id)
    for entry in entries:
        await feed.publish_to(channels[entry.id], "post.deleted", {"post_id": entry.id})

    await notify_many(
        session,
        [i for i in registered_ids if i not in ticket_holders],
        f'The event "{title}" has been cancelled',
        from_id=current_user.id,
    )
    await notify_many(
        session,
        list(ticket_holders),
        f'The event "{title}" has been cancelled: your ticket will be refunded',
        from_id=current_user.id,
    )
    await tickets.tell_by_hand(session, title, by_hand)


# ---------------------------------------------------------------------------
# Self-registration
# ---------------------------------------------------------------------------


@router.post(
    "/{event_id}/register",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Register current user for an event",
)
async def register_for_event(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await session.execute(_event_q().where(Event.id == event_id))
    event = result.scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )

    if any(u.id == current_user.id for u in event.registered_users):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Already registered"
        )

    if event.price is not None:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="This event is paid: buy a ticket (POST /event/{id}/checkout)",
        )

    if await tickets.is_full(session, event):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Event is full"
        )

    event.registered_users.append(current_user)
    await session.flush()
    await chat.sync_event_member(session, event.id, current_user.id)
    await session.commit()

    await notify(
        session,
        current_user.id,
        f'You are registered for "{event.title}"',
    )


@router.delete(
    "/{event_id}/register",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unregister current user from an event",
)
async def unregister_from_event(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await session.execute(_event_q().where(Event.id == event_id))
    event = result.scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )

    registered = next(
        (u for u in event.registered_users if u.id == current_user.id), None
    )
    if registered is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not registered for this event",
        )

    event.registered_users.remove(registered)
    await session.flush()
    await chat.sync_event_member(session, event.id, current_user.id)
    await session.commit()


# ---------------------------------------------------------------------------
# Check-in / attendance (F4)
# ---------------------------------------------------------------------------


@router.post(
    "/{event_id}/checkin/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Check in a user (the event's organisers)",
)
async def checkin_user(
    event_id: int,
    user_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _organised(session, event_id, current_user)

    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    if any(u.id == user_id for u in event.attendees):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="User already checked in"
        )

    event.attendees.append(target)
    await session.commit()


@router.delete(
    "/{event_id}/checkin/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Undo a check-in (the event's organisers)",
)
async def undo_checkin(
    event_id: int,
    user_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _organised(session, event_id, current_user)

    target = next((u for u in event.attendees if u.id == user_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not checked in"
        )

    event.attendees.remove(target)
    await session.commit()


# ---------------------------------------------------------------------------
# Event staff (E1)
# ---------------------------------------------------------------------------


async def _staffable(session: AsyncSession, event_id: int, user: User) -> Event:
    """Assigning staff: the creator, the `staff` role and admins (not event staff)."""
    event = await _load(session, event_id)
    if not (_has_role(user, ROLE_STAFF, ROLE_ADMIN) or event.creator_id == user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Not authorized")
    return event


@router.post(
    "/{event_id}/staff/{user_id}",
    response_model=EventOut,
    summary="Make a member staff of an event (creator, staff, admin)",
)
async def add_event_staff(
    event_id: int,
    user_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _staffable(session, event_id, current_user)
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    if any(u.id == user_id for u in event.staff):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Already staff of this event"
        )
    event.staff.append(target)
    await session.flush()
    await chat.sync_event_member(session, event.id, user_id)
    await session.commit()
    log.info(
        "User %d made user %d staff of event %d", current_user.id, user_id, event_id
    )

    await notify(
        session,
        user_id,
        f'You are now staff for "{event.title}"',
        from_id=current_user.id,
    )
    return _to_schema(await _load(session, event_id), current_user.id)


@router.delete(
    "/{event_id}/staff/{user_id}",
    response_model=EventOut,
    summary="Remove a member from an event's staff (creator, staff, admin)",
)
async def remove_event_staff(
    event_id: int,
    user_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _staffable(session, event_id, current_user)
    target = next((u for u in event.staff if u.id == user_id), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not staff of this event")
    event.staff.remove(target)
    await session.flush()
    await chat.sync_event_member(session, event.id, user_id)
    await session.commit()
    log.info(
        "User %d removed user %d from the staff of event %d",
        current_user.id,
        user_id,
        event_id,
    )

    await notify(
        session,
        user_id,
        f'You are no longer staff for "{event.title}"',
        from_id=current_user.id,
    )
    return _to_schema(await _load(session, event_id), current_user.id)


# ---------------------------------------------------------------------------
# Registrants (E1): organisers only
# ---------------------------------------------------------------------------


def _registrants_q(event_id: int, q: str | None, checked_in: bool | None):
    attended = exists().where(
        and_(
            event_attendances.c.event_id == event_id,
            event_attendances.c.user_id == User.id,
        )
    )
    stmt = (
        select(User, attended.label("checked_in"))
        .join(event_registrations, event_registrations.c.user_id == User.id)
        .where(event_registrations.c.event_id == event_id)
        .order_by(User.name, User.firstname, User.id)
    )
    if q:
        term = f"%{q}%"
        stmt = stmt.where(
            or_(
                User.firstname.ilike(term),
                User.name.ilike(term),
                User.username.ilike(term),
            )
        )
    if checked_in is not None:
        stmt = stmt.where(attended if checked_in else ~attended)
    return stmt


@router.get(
    "/{event_id}/registrants",
    response_model=Page[RegistrantOut],
    summary="Who registered, with their check-in (the event's organisers)",
)
async def list_registrants(
    event_id: int,
    q: str | None = Query(
        default=None, max_length=128, description="Part of a name or username"
    ),
    checked_in: bool | None = Query(
        default=None, description="Only those checked in, or not"
    ),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    await _organised(session, event_id, current_user)
    stmt = _registrants_q(event_id, q, checked_in)
    total = await session.scalar(
        select(func.count()).select_from(stmt.order_by(None).subquery())
    )
    rows = (await session.execute(stmt.limit(limit).offset(offset))).all()
    return {
        "items": [
            RegistrantOut(**_card(user).model_dump(), checked_in=bool(done))
            for user, done in rows
        ],
        "total": total or 0,
        "limit": limit,
        "offset": offset,
    }


def _csv_cell(value: str) -> str:
    # A cell starting with = + - @ would run as a formula in a spreadsheet.
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


@router.get(
    "/{event_id}/registrants.csv",
    summary="The attendance sheet as CSV: name, username, check-in (the event's organisers)",
    response_class=Response,
)
async def registrants_csv(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    await _organised(session, event_id, current_user)
    rows = (await session.execute(_registrants_q(event_id, None, None))).all()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["firstname", "name", "username", "checked_in"])
    for user, done in rows:
        writer.writerow(
            [
                _csv_cell(user.firstname),
                _csv_cell(user.name),
                _csv_cell(user.username),
                "yes" if done else "no",
            ]
        )
    return Response(
        content=out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="event-{event_id}-registrants.csv"'
        },
    )


# ---------------------------------------------------------------------------
# Retention (GDPR): registrations and attendance become counts
# ---------------------------------------------------------------------------


async def purge_event_attendance(
    session: AsyncSession, months: int, now: datetime | None = None, batch: int = 50
) -> int:
    """Fold the registrations and attendance of events that ended more than
    `months` (30-day months) ago into `event_stats`, and delete the rows.
    Returns how many events were processed."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    has_rows = or_(
        exists().where(event_registrations.c.event_id == Event.id),
        exists().where(event_attendances.c.event_id == Event.id),
    )
    ids = (
        (
            await session.execute(
                select(Event.id).where(Event.end_date < cutoff, has_rows).limit(batch)
            )
        )
        .scalars()
        .all()
    )
    for event_id in ids:
        registered = await session.scalar(
            select(func.count()).where(event_registrations.c.event_id == event_id)
        )
        attended = await session.scalar(
            select(func.count()).where(event_attendances.c.event_id == event_id)
        )
        stats = await session.get(EventStats, event_id)
        if stats is None:
            session.add(
                EventStats(event_id=event_id, registered=registered, attended=attended)
            )
        else:
            # Registered after an earlier purge (the event's dates moved): add up.
            stats.registered += registered
            stats.attended += attended
        await session.execute(
            delete(event_registrations).where(
                event_registrations.c.event_id == event_id
            )
        )
        await session.execute(
            delete(event_attendances).where(event_attendances.c.event_id == event_id)
        )
    await session.commit()
    return len(ids)


@poller("purge_event_attendance", every=timedelta(days=1))
async def _purge_event_attendance_daily(session: AsyncSession) -> int:
    months = (await load_settings(session)).event_retention_months
    return await purge_event_attendance(session, months)


@export_section("events")
async def _export_events(session: AsyncSession, user) -> dict:
    """The events the user created, registered for, staffed and attended."""
    me = (
        await session.execute(
            select(User)
            .options(
                selectinload(User.created_events),
                selectinload(User.registered_events),
                selectinload(User.staff_events),
                selectinload(User.attended_events),
            )
            .where(User.id == user.id)
        )
    ).scalar_one()

    def brief(events) -> list[dict]:
        return [
            {"id": e.id, "title": e.title, "start_date": e.start_date.isoformat()}
            for e in sorted(events, key=lambda e: (e.start_date, e.id))
        ]

    return {
        "created": brief(me.created_events),
        "registered": brief(me.registered_events),
        "staff": brief(me.staff_events),
        "attended": brief(me.attended_events),
    }


# --- Photo ---


async def _editable_event(session: AsyncSession, event_id: int, user: User) -> Event:
    """The event, for admins, staff and its creator; 404 or 403 otherwise."""
    result = await session.execute(_event_q().where(Event.id == event_id))
    event = result.scalar_one_or_none()
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Event not found")
    if not _has_role(user, ROLE_ADMIN, ROLE_STAFF) and event.creator_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Not authorized")
    return event


@router.post(
    "/{event_id}/photo",
    response_model=EventOut,
    summary="Set the event's photo, stripped of its metadata (admin/staff or creator)",
)
async def set_photo(
    event_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _editable_event(session, event_id, current_user)
    data = await file.read(PHOTO_MAX_BYTES + 1)
    if len(data) > PHOTO_MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="File too large")
    try:
        # In a thread: up to a second of CPU that would hold every other request.
        image = await asyncio.to_thread(reencode, data, PHOTO_MAX_BYTES)
    except InvalidImage:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Not an image"
        )
    old = event.photo_path
    stamp = utcnow().strftime("%Y%m%d%H%M%S%f")
    path = f"{PHOTO_FOLDER}/{event.id}/{stamp}.{image.extension}"
    try:
        await app_files.put(path, image.data)
    except Exception:
        log.warning("Could not store the photo of event %d", event.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
        )
    event.photo_path = path
    await session.commit()
    if old:
        await _remove_photo(old, event.id)
    result = await session.execute(_event_q().where(Event.id == event.id))
    return _to_schema(result.scalar_one(), current_user.id)


@router.delete(
    "/{event_id}/photo",
    response_model=EventOut,
    summary="Remove the event's photo (admin/staff or creator)",
)
async def delete_photo(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    event = await _editable_event(session, event_id, current_user)
    old = event.photo_path
    event.photo_path = None
    await session.commit()
    if old:
        await _remove_photo(old, event.id)
    result = await session.execute(_event_q().where(Event.id == event.id))
    return _to_schema(result.scalar_one(), current_user.id)


@router.get("/{event_id}/photo", summary="The event's photo")
async def get_photo(
    event_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    # Every member sees every event, so its picture too.
    event = await session.get(Event, event_id)
    if event is None or event.photo_path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No photo")
    try:
        data = await app_files.get(event.photo_path)
    except Exception:
        log.warning("Could not read the photo of event %d", event.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
        )
    extension = event.photo_path.rsplit(".", 1)[-1]
    return Response(
        content=data,
        media_type="image/" + {"jpg": "jpeg"}.get(extension, extension),
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, max-age=3600",
        },
    )
