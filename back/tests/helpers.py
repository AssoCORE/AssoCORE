"""Test helpers shared across modules.

Accounts are created by invitation or by an admin (A2), so tests that just need a
user create it as an admin would: `await register(client, payload)` is
`POST /user/` with a test admin's token.
"""

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.security import create_access_token, hash_password
from app.db.database import get_session
from app.db.models import Role, User
from app.main import app

TEST_ADMIN = "zz_test_account_creator"


async def _session():
    # The session the `client` fixture installed for the app.
    gen = app.dependency_overrides[get_session]()
    return await gen.__anext__()


async def creator_headers() -> dict:
    """Bearer headers of a dedicated admin, created on first use."""
    session = await _session()
    admin = (
        await session.execute(
            select(User).options(selectinload(User.roles)).where(User.username == TEST_ADMIN)
        )
    ).scalars().first()
    role = (await session.execute(select(Role).where(Role.name == "admin"))).scalar_one()
    if admin is None:
        admin = User(
            name="Creator", firstname="Test", username=TEST_ADMIN,
            password=hash_password("Test@1234!"), mail=f"{TEST_ADMIN}@example.com",
            roles=[role],
        )
        session.add(admin)
        await session.commit()
    elif role not in admin.roles:
        # Some tests strip every other admin from the shared database.
        admin.roles.append(role)
        await session.commit()
    return {"Authorization": f"Bearer {create_access_token(admin.id).token}"}


async def register(client, payload: dict):
    """Create an account the way an admin does. Returns the response."""
    return await client.post("/user/", json=payload, headers=await creator_headers())
