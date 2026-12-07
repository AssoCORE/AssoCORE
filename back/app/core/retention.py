"""Retention purges for data that has no feature module of its own (GDPR art. 5(1)(e)).

Each purge reads its period from the settings at every run, so an admin's change
applies at the next daily run. The role audit log's purge lives in `core/roles.py`.
"""

from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import load_settings
from app.core.worker import poller, utcnow
from app.db.models import Notification, NotificationLink, Reminder, Setting

DAILY = timedelta(days=1)


async def purge_notifications(
    session: AsyncSession, months: int, now: datetime | None = None
) -> int:
    """Delete notifications sent more than `months` (30-day months) ago."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    old = select(Notification.id).where(Notification.date < cutoff)
    # Explicit: SQLite, in tests, doesn't enforce the links' ON DELETE CASCADE.
    await session.execute(
        delete(NotificationLink).where(NotificationLink.notification_id.in_(old))
    )
    result = await session.execute(
        delete(Notification).where(Notification.date < cutoff)
    )
    await session.commit()
    return result.rowcount or 0


async def purge_reminders(
    session: AsyncSession, days: int, now: datetime | None = None
) -> int:
    """Delete reminders whose date is more than `days` days past."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    result = await session.execute(delete(Reminder).where(Reminder.date < cutoff))
    await session.commit()
    return result.rowcount or 0


async def purge_settings_authors(
    session: AsyncSession, months: int, now: datetime | None = None
) -> int:
    """Forget who changed a setting once the change is as old as the role audit
    log keeps: both trace admin actions. The value itself stays."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    result = await session.execute(
        update(Setting)
        .where(Setting.updated_by.is_not(None), Setting.updated_at < cutoff)
        .values(updated_by=None)
    )
    await session.commit()
    return result.rowcount or 0


@poller("purge_notifications", every=DAILY)
async def _purge_notifications_daily(session: AsyncSession) -> int:
    months = (await load_settings(session)).notification_retention_months
    return await purge_notifications(session, months)


@poller("purge_reminders", every=DAILY)
async def _purge_reminders_daily(session: AsyncSession) -> int:
    days = (await load_settings(session)).reminder_retention_days
    return await purge_reminders(session, days)


@poller("purge_settings_authors", every=DAILY)
async def _purge_settings_authors_daily(session: AsyncSession) -> int:
    months = (await load_settings(session)).role_audit_retention_months
    return await purge_settings_authors(session, months)
