"""Startup seeding (#384): every account holds `member`, the bootstrap admin included."""

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.models import Role, User
from app.db.seed import backfill_member_role, seed_admin_user


async def _roles_of(db_session, username: str) -> set[str]:
    db_session.expire_all()
    user = (
        await db_session.execute(
            select(User)
            .options(selectinload(User.roles))
            .where(User.username == username)
        )
    ).scalar_one()
    return {r.name for r in user.roles}


async def test_the_bootstrap_admin_is_a_member_too(db_session, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "seed_boot_admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "Test@1234!")
    monkeypatch.setenv("ADMIN_EMAIL", "seed_boot_admin@example.com")

    await seed_admin_user(db_session)

    assert await _roles_of(db_session, "seed_boot_admin") == {"admin", "member"}


async def test_the_backfill_gives_member_to_every_account_without_it(db_session):
    admin = (
        await db_session.execute(select(Role).where(Role.name == "admin"))
    ).scalar_one()
    for username, roles in (("seed_admin_only", [admin]), ("seed_roleless", [])):
        db_session.add(
            User(
                name="S",
                firstname="S",
                username=username,
                password="x",
                mail=f"{username}@example.com",
                roles=roles,
            )
        )
    await db_session.commit()

    await backfill_member_role(db_session)

    assert await _roles_of(db_session, "seed_admin_only") == {"admin", "member"}
    assert await _roles_of(db_session, "seed_roleless") == {"member"}
