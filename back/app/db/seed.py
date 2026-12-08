"""Idempotent startup seeding: default roles, a bootstrap admin, a role backfill,
the default shared folders and expense categories.

Runs from the app lifespan rather than from `init_db()` so `database.py` stays free of
password-hashing concerns.
"""

import logging
import os

from sqlalchemy.exc import IntegrityError
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.expenses import seed_categories
from app.core.roles import DEFAULT_ROLES, ROLE_ADMIN, ROLE_MEMBER
from app.core.shared_folders import seed_shared_folders
from app.core.security import hash_password
from app.db.database import async_session
from app.db.models import Role, User

log = logging.getLogger(__name__)


async def seed_roles(session) -> None:
    result = await session.execute(
        select(Role.name).where(Role.name.in_(DEFAULT_ROLES))
    )
    existing = set(result.scalars().all())
    missing = [name for name in DEFAULT_ROLES if name not in existing]
    if not missing:
        return
    session.add_all([Role(name=name) for name in missing])
    try:
        await session.commit()
        log.info("Seeded roles: %s", ", ".join(missing))
    except IntegrityError:
        # Another replica won the race on the unique index — its rows are just as good.
        await session.rollback()


async def seed_admin_user(session) -> None:
    username = os.getenv("ADMIN_USERNAME", "admin")
    password = os.getenv("ADMIN_PASSWORD")
    if not password:
        log.warning(
            "ADMIN_PASSWORD is not set — skipping admin bootstrap. "
            "No user will hold the %r role until one is granted manually.",
            ROLE_ADMIN,
        )
        return

    admin_role = (
        (await session.execute(select(Role).where(Role.name == ROLE_ADMIN)))
        .scalars()
        .first()
    )
    if admin_role is None:
        log.warning("Role %r missing — cannot bootstrap the admin user", ROLE_ADMIN)
        return
    member_role = (
        (await session.execute(select(Role).where(Role.name == ROLE_MEMBER)))
        .scalars()
        .all()
    )

    result = await session.execute(
        select(User).options(selectinload(User.roles)).where(User.username == username)
    )
    user = result.scalars().first()

    if user is not None:
        # Never touch an existing account's password — only make sure it is an admin.
        if admin_role not in user.roles:
            user.roles.append(admin_role)
            await session.commit()
            log.info(
                "Granted the bootstrap admin (user %d) the %r role", user.id, ROLE_ADMIN
            )
        return

    user = User(
        name=os.getenv("ADMIN_NAME", "Admin"),
        firstname=os.getenv("ADMIN_FIRSTNAME", "AssoCORE"),
        username=username,
        password=hash_password(password),
        mail=os.getenv("ADMIN_EMAIL", "admin@assocore.local"),
        # `member` too: every account keeps it (set_roles never removes it).
        roles=[admin_role, *member_role],
    )
    session.add(user)
    try:
        await session.commit()
        log.info("Bootstrapped the admin account (user %d)", user.id)
    except IntegrityError:
        await session.rollback()


async def backfill_member_role(session) -> None:
    """Give the member role to every account without it.

    Every account keeps `member` (set_roles never removes it). Without this, the
    bootstrap admin seeded before #384, and everyone who registered before RBAC
    existed, would miss what `member` is granted, and role-less ones would fail any
    `require_roles` check.
    """
    member = (
        (await session.execute(select(Role).where(Role.name == ROLE_MEMBER)))
        .scalars()
        .first()
    )
    if member is None:
        return

    result = await session.execute(select(User).options(selectinload(User.roles)))
    patched = 0
    for user in result.scalars().all():
        if member not in user.roles:
            user.roles.append(member)
            patched += 1
    if patched:
        await session.commit()
        log.info("Backfilled the %r role onto %d user(s)", ROLE_MEMBER, patched)


async def seed_all() -> None:
    async with async_session() as session:
        await seed_roles(session)
        await seed_admin_user(session)
        await backfill_member_role(session)
        await seed_shared_folders(session)
        await seed_categories(session)
