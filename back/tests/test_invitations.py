"""Invitations (A2): invite, accept, resend, revoke, bulk, retention, and the end of public sign-up."""

import itertools
import re
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.core import worker as worker_mod
from app.core.invitations import BULK_MAX, purge_invitations
from app.core.worker import Worker, utcnow
from app.db.models import Invitation, RoleChangeLog, Setting
from tests.test_roles import _admin, _auth, _grant, _names, _register_and_login

_n = itertools.count()


@pytest.fixture
def outbox():
    """Captures invitation emails instead of sending them."""
    sent: list[dict] = []

    async def _capture(**kwargs):
        sent.append(kwargs)
        return True

    with patch("app.core.invitations.send_mail", side_effect=_capture):
        yield sent


def _token(mail: dict) -> str:
    return re.search(r"(?:token=|/invitation/)([\w-]+)", mail["body"]).group(1)


def _email(prefix: str = "invitee") -> str:
    return f"{prefix}_{next(_n)}@example.com"


async def _staff(client, db_session):
    user, tokens = await _register_and_login(client, "inviter")
    await _grant(db_session, user["id"], "staff")
    return user, tokens


async def _invite(client, tokens, email, roles=None):
    body = {"email": email, **({"roles": roles} if roles is not None else {})}
    return await client.post("/invitation/", json=body, headers=_auth(tokens))


def _accept_body(prefix="joiner"):
    n = next(_n)
    return {
        "username": f"{prefix}_{n}",
        "firstname": "New",
        "name": "Member",
        "password": "Test@1234!",
    }


# --- public sign-up is gone ---


async def test_public_registration_is_closed(client):
    payload = {**_accept_body("stranger"), "mail": _email("stranger")}
    assert (await client.post("/user/", json=payload)).status_code in (401, 403)

    _, member = await _register_and_login(client, "plain")
    resp = await client.post("/user/", json=payload, headers=_auth(member))
    assert resp.status_code == 403


# --- inviting and accepting ---


async def test_staff_invites_and_the_invitee_joins(client, db_session, outbox):
    inviter, tokens = await _staff(client, db_session)
    email = _email()

    resp = await _invite(client, tokens, email)

    assert resp.status_code == 201, resp.text
    inv = resp.json()
    assert (inv["email"], inv["status"], inv["roles"], inv["invited_by"]) == (
        email, "pending", [], inviter["id"],
    )
    assert "token" not in str(inv)
    assert [m["to"] for m in outbox] == [email]
    token = _token(outbox[0])
    assert f"/invitation/{token}\n" in outbox[0]["body"]  # the front's route

    shown = await client.get(f"/public/invitation/{token}")
    assert shown.status_code == 200
    assert shown.json()["email"] == email
    assert shown.json()["inviter_firstname"] == inviter["firstname"]

    body = {**_accept_body(), "mail": "someone_else@example.com"}  # ignored
    joined = await client.post(f"/public/invitation/{token}/accept", json=body)

    assert joined.status_code == 201, joined.text
    me = (await client.get("/user/me", headers=_auth(joined.json()))).json()
    assert me["mail"] == email
    assert _names(me) == {"member"}
    # Deleted on acceptance, so the link is spent.
    assert (await db_session.execute(select(Invitation).where(Invitation.id == inv["id"]))).first() is None
    assert (await client.get(f"/public/invitation/{token}")).status_code == 404
    again = await client.post(f"/public/invitation/{token}/accept", json=_accept_body())
    assert again.status_code == 404


async def test_a_taken_username_leaves_the_invitation_usable(client, db_session, outbox):
    _, tokens = await _staff(client, db_session)
    await _invite(client, tokens, _email())
    token = _token(outbox[0])
    taken, _ = await _register_and_login(client, "taken")

    body = {**_accept_body(), "username": taken["username"]}
    resp = await client.post(f"/public/invitation/{token}/accept", json=body)

    assert resp.status_code == 409
    assert (await client.get(f"/public/invitation/{token}")).status_code == 200


async def test_bad_tokens_get_the_same_404(client):
    for path in ("/public/invitation/nope", "/public/invitation/nope/accept"):
        resp = (
            await client.get(path)
            if path.endswith("nope")
            else await client.post(path, json=_accept_body())
        )
        assert resp.status_code == 404


async def test_an_expired_invitation_cannot_be_used(client, db_session, outbox):
    _, tokens = await _staff(client, db_session)
    inv = (await _invite(client, tokens, _email())).json()
    row = await db_session.get(Invitation, inv["id"])
    row.expires_at = utcnow() - timedelta(minutes=1)
    await db_session.commit()

    token = _token(outbox[0])
    assert (await client.get(f"/public/invitation/{token}")).status_code == 404
    listed = await client.get("/invitation/?status=expired", headers=_auth(tokens))
    assert inv["id"] in [i["id"] for i in listed.json()["items"]]


async def test_accept_validates_the_new_account(client, db_session, outbox):
    _, tokens = await _staff(client, db_session)
    await _invite(client, tokens, _email())
    token = _token(outbox[0])

    weak = {**_accept_body(), "password": "short"}
    assert (await client.post(f"/public/invitation/{token}/accept", json=weak)).status_code == 422


# --- who may invite, and with which roles ---


async def test_members_and_strangers_cannot_invite(client):
    _, member = await _register_and_login(client, "nostaff")
    assert (await _invite(client, member, _email())).status_code == 403
    assert (await client.post("/invitation/", json={"email": _email()})).status_code in (401, 403)
    assert (await client.get("/invitation/", headers=_auth(member))).status_code == 403


async def test_only_admins_grant_extra_roles(client, db_session, outbox):
    _, staff = await _staff(client, db_session)
    assert (await _invite(client, staff, _email(), ["staff"])).status_code == 403
    # `member` alone is no extra role.
    assert (await _invite(client, staff, _email(), ["member"])).status_code == 201

    admin, admin_tokens = await _admin(client, db_session, "role_inviter")
    assert (await _invite(client, admin_tokens, _email(), ["wizard"])).status_code == 422

    resp = await _invite(client, admin_tokens, _email(), ["staff"])
    assert resp.status_code == 201
    joined = await client.post(
        f"/public/invitation/{_token(outbox[-1])}/accept", json=_accept_body()
    )
    me = (await client.get("/user/me", headers=_auth(joined.json()))).json()
    assert _names(me) == {"member", "staff"}
    # Granted through set_roles: audited, by the inviter.
    audit = (
        await db_session.execute(
            select(RoleChangeLog.changed_by).where(RoleChangeLog.user_id == me["id"])
        )
    ).scalars().all()
    assert audit == [admin["id"]]


async def test_existing_accounts_and_pending_invitations_are_refused(client, db_session, outbox):
    _, tokens = await _staff(client, db_session)
    existing, _ = await _register_and_login(client, "already")
    assert (await _invite(client, tokens, existing["mail"])).status_code == 409

    email = _email()
    assert (await _invite(client, tokens, email)).status_code == 201
    assert (await _invite(client, tokens, email)).status_code == 409


# --- bulk ---


async def test_bulk_invites_and_reports_what_it_skipped(client, db_session, outbox):
    _, tokens = await _staff(client, db_session)
    existing, _ = await _register_and_login(client, "bulk_existing")
    pending = _email("bulk_pending")
    await _invite(client, tokens, pending)
    outbox.clear()
    fresh = [_email("bulk"), _email("bulk")]

    resp = await client.post(
        "/invitation/bulk",
        json={"emails": [*fresh, fresh[0], existing["mail"], pending]},
        headers=_auth(tokens),
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert sorted(i["email"] for i in body["invited"]) == sorted(fresh)
    assert {(s["email"], s["reason"]) for s in body["skipped"]} == {
        (fresh[0], "duplicate"),
        (existing["mail"], "account_exists"),
        (pending, "already_invited"),
    }
    assert sorted(m["to"] for m in outbox) == sorted(fresh)


async def test_bulk_is_capped(client, db_session):
    _, tokens = await _staff(client, db_session)
    emails = [f"cap_{i}@example.com" for i in range(BULK_MAX + 1)]
    resp = await client.post("/invitation/bulk", json={"emails": emails}, headers=_auth(tokens))
    assert resp.status_code == 422


# --- list, resend, revoke ---


async def test_resend_replaces_the_link(client, db_session, outbox):
    _, tokens = await _staff(client, db_session)
    inv = (await _invite(client, tokens, _email())).json()
    old = _token(outbox[-1])

    resp = await client.post(f"/invitation/{inv['id']}/resend", headers=_auth(tokens))

    assert resp.status_code == 200
    new = _token(outbox[-1])
    assert new != old
    assert (await client.get(f"/public/invitation/{old}")).status_code == 404
    assert (await client.get(f"/public/invitation/{new}")).status_code == 200


async def test_revoke_cancels_the_link(client, db_session, outbox):
    _, tokens = await _staff(client, db_session)
    inv = (await _invite(client, tokens, _email())).json()
    token = _token(outbox[-1])

    resp = await client.post(f"/invitation/{inv['id']}/revoke", headers=_auth(tokens))

    assert resp.status_code == 200
    assert resp.json()["status"] == "revoked"
    assert (await client.get(f"/public/invitation/{token}")).status_code == 404
    assert (await client.post(f"/invitation/{inv['id']}/revoke", headers=_auth(tokens))).status_code == 409
    assert (await client.post(f"/invitation/{inv['id']}/resend", headers=_auth(tokens))).status_code == 409
    revoked = await client.get("/invitation/?status=revoked", headers=_auth(tokens))
    assert inv["id"] in [i["id"] for i in revoked.json()["items"]]
    pending = await client.get("/invitation/?status=pending", headers=_auth(tokens))
    assert inv["id"] not in [i["id"] for i in pending.json()["items"]]


async def test_unknown_invitation_and_bad_status(client, db_session):
    _, tokens = await _staff(client, db_session)
    assert (await client.post("/invitation/999999/revoke", headers=_auth(tokens))).status_code == 404
    assert (await client.get("/invitation/?status=accepted", headers=_auth(tokens))).status_code == 422


# --- GDPR ---


async def test_expired_and_revoked_invitations_are_purged(db_session):
    now = utcnow()
    old = now - timedelta(days=31)
    rows = [
        Invitation(email=_email("p"), token_hash=f"h{next(_n)}", roles=[], expires_at=old),
        Invitation(email=_email("p"), token_hash=f"h{next(_n)}", roles=[],
                   expires_at=now + timedelta(days=5), revoked_at=old),
        Invitation(email=_email("p"), token_hash=f"h{next(_n)}", roles=[],
                   expires_at=now - timedelta(days=29)),
        Invitation(email=_email("p"), token_hash=f"h{next(_n)}", roles=[],
                   expires_at=now + timedelta(days=5)),
    ]
    db_session.add_all(rows)
    await db_session.commit()
    ids = [r.id for r in rows]

    assert await purge_invitations(db_session, days=30, now=now) == 2

    left = (await db_session.execute(select(Invitation.id).where(Invitation.id.in_(ids)))).scalars().all()
    assert sorted(left) == sorted(ids[2:])


async def test_the_daily_purge_reads_its_setting(db_session):
    row = Invitation(email=_email("s"), token_hash=f"h{next(_n)}", roles=[],
                     expires_at=utcnow() - timedelta(days=3))
    db_session.add(row)
    db_session.add(Setting(key="invitation_retention_days", value=2))
    await db_session.commit()

    @asynccontextmanager
    async def factory():
        yield db_session

    poller = replace(worker_mod._pollers["purge_invitations"], idle_since=None)
    assert poller.every == timedelta(days=1)
    try:
        await Worker(factory, pollers={"p": poller}).run_once()
        assert await db_session.get(Invitation, row.id) is None
    finally:
        await db_session.delete(await db_session.get(Setting, "invitation_retention_days"))
        await db_session.commit()


async def test_export_and_erasure_of_the_inviter(client, db_session, outbox):
    inviter, tokens = await _staff(client, db_session)
    email = _email()
    inv = (await _invite(client, tokens, email)).json()

    export = (await client.get("/user/me/export", headers=_auth(tokens))).json()
    assert [(i["email"], i["status"]) for i in export["invitations_sent"]] == [(email, "pending")]

    assert (await client.delete("/user/me", headers=_auth(tokens))).status_code in (200, 204)

    row = await db_session.get(Invitation, inv["id"])
    await db_session.refresh(row)
    assert row.invited_by is None
    # The invitee can still join; the page just names no inviter.
    shown = await client.get(f"/public/invitation/{_token(outbox[-1])}")
    assert shown.json()["inviter_firstname"] is None
