"""Creating notifications.

Every caller here is a side effect of some *other* action — registering for an
event, an admin editing one. That action has already been committed by the time
these run, and they manage their own commit/rollback, so a notification that
fails to insert rolls back only itself and leaves the triggering action intact.
That is why nothing in this module raises: a user who successfully registered
for an event must not see a 500 because the courtesy notification failed.

Same posture as the best-effort Nextcloud calls in `routes/user.py`.
"""

import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable, Iterable

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.realtime import publish, user_channel
from app.db.models import Notification, NotificationLink, Role, User

log = logging.getLogger(__name__)


async def notify(
    session: AsyncSession,
    user_id: int,
    message: str,
    from_id: int | None = None,
) -> bool:
    """Send one notification. Returns whether it was stored.

    `from_id` is who caused it, or None when the system did.
    """
    return await notify_many(session, [user_id], message, from_id) == 1


async def notify_many(
    session: AsyncSession,
    user_ids: Iterable[int],
    message: str,
    from_id: int | None = None,
    link: str | None = None,
) -> int:
    """Send the same notification to several users. Returns how many were stored.

    `link` is where clicking it leads, a frontend path (`/poll?poll=3`)."""
    ids = list(dict.fromkeys(user_ids))  # de-duplicate, keep order
    if not ids:
        return 0

    try:
        rows = [
            Notification(
                user_id=uid,
                message=message,
                from_id=from_id,
                link_row=NotificationLink(url=link) if link else None,
            )
            for uid in ids
        ]
        session.add_all(rows)
        await session.commit()
    except Exception:
        # Deliberately broad: a driver-level or connection error is not a
        # SQLAlchemyError, and letting one through would 500 a request whose
        # actual work already succeeded. `Exception` still lets BaseException
        # (CancelledError, KeyboardInterrupt) propagate, which it must.
        try:
            # Roll back only these rows — the trigger was committed already.
            await session.rollback()
        except Exception:
            log.warning("Rollback after a failed notification also failed")
        log.warning(
            "Failed to store notification for %d user(s)", len(ids), exc_info=True
        )
        return 0

    # A live hint for whoever is connected; publish() never raises. Only the ID
    # travels: clients fetch the notification itself over REST.
    for row in rows:
        await publish(user_channel(row.user_id), "notification", {"id": row.id})
    return len(ids)


async def upsert_notification(
    session: AsyncSession,
    user_id: int,
    message: str,
    *,
    replaces: int | None,
    link: str | None = None,
    from_id: int | None = None,
    on_created: Callable[[int], Awaitable[None]] | None = None,
) -> int | None:
    """One notification that a repeated trigger updates rather than multiplies
    (new comments on a post, new messages in a conversation).

    `replaces` is the notification the caller recorded for this trigger last
    time. When it still exists and belongs to `user_id`, it is rewritten in
    place: new message and date, unread again. Otherwise a new one is created
    and `on_created(notification_id)` runs before the commit, so the caller can
    record it in its own table in the same transaction. Same contract as
    `notify()`: call it after committing the trigger; it never raises. Returns
    the notification's ID, or None when nothing was stored.
    """
    try:
        row = (
            await session.get(Notification, replaces) if replaces is not None else None
        )
        if row is not None and row.user_id != user_id:
            row = None
        if row is not None:
            # session.get() loaded link_row (lazy="selectin").
            row.message, row.from_id, row.read = message, from_id, False
            row.date = datetime.now(timezone.utc)
            if link is not None:
                if row.link_row is None:
                    row.link_row = NotificationLink(url=link)
                else:
                    row.link_row.url = link
        else:
            row = Notification(user_id=user_id, message=message, from_id=from_id)
            if link is not None:
                row.link_row = NotificationLink(url=link)
            session.add(row)
            await session.flush()
            if on_created is not None:
                await on_created(row.id)
        await session.commit()
    except Exception:
        # Broad on purpose, as in notify_many().
        try:
            await session.rollback()
        except Exception:
            log.warning("Rollback after a failed notification also failed")
        log.warning(
            "Failed to upsert a notification for user %d", user_id, exc_info=True
        )
        return None

    await publish(user_channel(user_id), "notification", {"id": row.id})
    return row.id


async def mark_notification_read(
    session: AsyncSession, user_id: int, notification_id: int | None
) -> None:
    """Mark one of `user_id`'s notifications read, when the thing it announced
    has been seen (a conversation read up to its end). Same contract as
    `notify()`: after the trigger's commit, never raises."""
    if notification_id is None:
        return
    try:
        result = await session.execute(
            update(Notification)
            .where(
                Notification.id == notification_id,
                Notification.user_id == user_id,
                Notification.read.is_(False),
            )
            .values(read=True)
        )
        await session.commit()
    except Exception:
        try:
            await session.rollback()
        except Exception:
            log.warning("Rollback after a failed notification also failed")
        log.warning(
            "Failed to mark notification %d read", notification_id, exc_info=True
        )
        return
    if result.rowcount:
        await publish(user_channel(user_id), "notification", {"id": notification_id})


async def notify_role(
    session: AsyncSession,
    role_name: str | None,
    message: str,
    from_id: int | None = None,
) -> int:
    """Notify every user, or every holder of `role_name` when one is given."""
    stmt = select(User.id)
    if role_name:
        stmt = stmt.where(User.roles.any(Role.name == role_name))
    try:
        result = await session.execute(stmt)
    except Exception:
        log.warning("Failed to resolve broadcast audience", exc_info=True)
        return 0
    return await notify_many(session, result.scalars().all(), message, from_id)


@erasure_step("notification_senders")
async def _erase_as_sender(session: AsyncSession, user) -> None:
    """The user's own notifications go with the account (delete cascade). The ones
    they sent to others stay, with the sender removed: `from_id` has no foreign
    key, so nothing else would clear it."""
    await session.execute(
        update(Notification).where(Notification.from_id == user.id).values(from_id=None)
    )


@export_section("notifications")
async def _export_notifications(session: AsyncSession, user) -> list[dict]:
    """The user's notifications, without the sender's ID (another person's)."""
    rows = (
        await session.execute(
            select(Notification)
            .where(Notification.user_id == user.id)
            .order_by(Notification.date, Notification.id)
        )
    ).scalars()
    return [
        {"date": n.date.isoformat(), "message": n.message, "read": n.read} for n in rows
    ]
