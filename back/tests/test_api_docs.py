"""API docs: public in development, admins only in production (A3, #213)."""

import itertools

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.models import Role, User
from app.main import docs_urls
from tests.helpers import register

_counter = itertools.count(1)


async def _login(client, prefix: str) -> tuple[dict, dict]:
    n = next(_counter)
    payload = {
        "name": "Docs",
        "firstname": "Test",
        "username": f"{prefix}_{n}",
        "password": "Test@1234!",
        "mail": f"{prefix}_{n}@example.com",
    }
    user = (await register(client, payload)).json()
    tokens = (
        await client.post(
            "/user/login",
            json={"username": payload["username"], "password": payload["password"]},
        )
    ).json()
    return user, {"Authorization": f"Bearer {tokens['access_token']}"}


async def _make_admin(db_session, user_id: int) -> None:
    user = (
        await db_session.execute(
            select(User).options(selectinload(User.roles)).where(User.id == user_id)
        )
    ).scalar_one()
    admin = (
        await db_session.execute(select(Role).where(Role.name == "admin"))
    ).scalar_one()
    user.roles.append(admin)
    await db_session.commit()


def test_production_turns_every_public_docs_url_off():
    assert docs_urls("production") == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }


def test_development_keeps_them():
    for environment in ("development", None):
        urls = docs_urls(environment)
        assert urls["docs_url"] == "/docs"
        assert urls["openapi_url"] == "/openapi.json"


async def test_admins_get_the_schema(client, db_session):
    user, headers = await _login(client, "docsadmin")
    await _make_admin(db_session, user["id"])

    resp = await client.get("/admin/openapi.json", headers=headers)

    assert resp.status_code == 200
    schema = resp.json()
    assert "/user/login" in schema["paths"]
    # The admin route itself stays out of the schema it serves.
    assert "/admin/openapi.json" not in schema["paths"]


async def test_members_and_anonymous_callers_do_not(client):
    _, headers = await _login(client, "docsmember")
    assert (await client.get("/admin/openapi.json", headers=headers)).status_code == 403
    assert (await client.get("/admin/openapi.json")).status_code in (401, 403)
