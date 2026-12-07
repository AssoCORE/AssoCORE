"""Creating an account: by an admin (`POST /user/`) or by accepting an invitation.

Both go through `add_account()` then `finish_account()`, so every account starts
the same way: `member`, a `NextcloudAccount` row, and a provisioned Nextcloud
account (or a queued retry).
"""

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.nextcloud import is_reserved_login, provision_nc_user
from app.core.nextcloud_jobs import PROVISION, SYNC, enqueue
from app.core.roles import ROLE_MEMBER
from app.core.security import hash_password
from app.db.models import NextcloudAccount, Role, User

log = logging.getLogger(__name__)


class UsernameTaken(Exception):
    pass


class EmailTaken(Exception):
    pass


async def email_has_account(session: AsyncSession, email: str) -> bool:
    found = await session.execute(select(User.id).where(User.mail == email))
    return found.first() is not None


async def add_account(
    session: AsyncSession,
    *,
    username: str,
    firstname: str,
    name: str,
    password: str,
    mail: str,
    phone: str | None = None,
    birth_date: datetime | None = None,
) -> User:
    """Add a new `member` to the session, without committing.

    Raises `UsernameTaken` or `EmailTaken`. The caller commits (with whatever
    else must land in the same transaction), then calls `finish_account()`.
    """
    if (
        await session.execute(select(User.id).where(User.username == username))
    ).first():
        raise UsernameTaken
    if is_reserved_login(username):
        # Nextcloud's admin login: it would map this member to the admin's account (#374).
        raise UsernameTaken
    if await email_has_account(session, mail):
        raise EmailTaken

    member = (
        (await session.execute(select(Role).where(Role.name == ROLE_MEMBER)))
        .scalars()
        .first()
    )
    user = User(
        name=name,
        firstname=firstname,
        username=username,
        password=hash_password(password),
        mail=mail,
        phone=phone,
        birth_date=birth_date,
        # Assigned before add(): on a transient object this initialises the collection
        # without a round-trip; appending after commit would lazy-load and blow up.
        roles=[member] if member else [],
        # The row every account has from the start: storage, erasure and the
        # reconcile job all read the Nextcloud login from it.
        nc_account=NextcloudAccount(nc_username=username),
    )
    session.add(user)
    await session.flush()
    return user


async def finish_account(session: AsyncSession, user: User) -> None:
    """After the commit: provision the matching Nextcloud account now, so the user
    can use their files at once. When Nextcloud is down, the worker retries."""
    try:
        await asyncio.to_thread(
            provision_nc_user,
            user.username,
            user.mail,
            f"{user.firstname} {user.name}",
        )
        user.nc_account.checked_at = datetime.now(timezone.utc)
        # Groups and quota of the new member's roles (#250).
        enqueue(session, SYNC, user.username, user.id)
    except Exception as e:
        log.warning(
            "Nextcloud provisioning for user %d failed (%s): queued for retry",
            user.id,
            type(e).__name__,
        )
        enqueue(session, PROVISION, user.username, user.id)
    await session.commit()
