"""Newsletter consent, external subscribers and unsubscribe links (F5, part 1)."""

import itertools
import re
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.core import worker as worker_mod
from app.core.newsletter import (
    CURRENT_WORDING,
    NEWSLETTER_CONSENT_WORDING,
    purge_pending_subscribers,
    unsubscribe_headers,
    unsubscribe_token,
)
from app.core.worker import utcnow
from app.db.models import NewsletterConsent, NewsletterSubscriber
from tests.test_invitations import _accept_body, _email, _invite, _staff, _token
from tests.test_roles import _admin, _auth, _grant, _register_and_login

_n = itertools.count()


@pytest.fixture
def outbox():
    sent: list[dict] = []

    async def _capture(**kwargs):
        sent.append(kwargs)
        return True

    with (
        patch("app.core.newsletter.send_mail", side_effect=_capture),
        patch("app.core.invitations.send_mail", side_effect=_capture),
    ):
        yield sent


async def _consents(db_session, **where):
    column = NewsletterConsent.user_id if "user_id" in where else NewsletterConsent.subscriber_id
    value = next(iter(where.values()))
    rows = await db_session.execute(
        select(NewsletterConsent.action, NewsletterConsent.source)
        .where(column == value)
        .order_by(NewsletterConsent.id)
    )
    return [tuple(r) for r in rows]


# --- the communication role ---


async def test_communication_is_a_role(client, db_session):
    _, admin = await _admin(client, db_session, "comm_admin")
    target, _ = await _register_and_login(client, "comm_target")

    resp = await client.put(
        f"/user/{target['id']}/roles", json={"roles": ["communication"]}, headers=_auth(admin)
    )

    assert resp.status_code == 200, resp.text
    assert {r["name"] for r in resp.json()["roles"]} == {"member", "communication"}


# --- members' own consent ---


async def test_members_start_unsubscribed_and_choose(client, db_session):
    user, tokens = await _register_and_login(client, "consent")

    first = (await client.get("/newsletter/subscription", headers=_auth(tokens))).json()
    assert (first["subscribed"], first["since"]) == (False, None)
    assert first["wording"] == {
        "version": CURRENT_WORDING, "text": NEWSLETTER_CONSENT_WORDING[CURRENT_WORDING],
    }

    on = await client.put("/newsletter/subscription", json={"subscribed": True}, headers=_auth(tokens))
    assert on.json()["subscribed"] is True
    # Setting the same status again writes nothing.
    await client.put("/newsletter/subscription", json={"subscribed": True}, headers=_auth(tokens))
    off = await client.put("/newsletter/subscription", json={"subscribed": False}, headers=_auth(tokens))
    assert off.json()["subscribed"] is False

    assert await _consents(db_session, user_id=user["id"]) == [
        ("opt_in", "profile"), ("opt_out", "profile"),
    ]


async def test_subscription_requires_login(client):
    assert (await client.get("/newsletter/subscription")).status_code in (401, 403)


async def test_the_invitation_checkbox_logs_consent(client, db_session, outbox):
    _, staff = await _staff(client, db_session)
    await _invite(client, staff, _email("nl_yes"))
    yes = await client.post(
        f"/public/invitation/{_token(outbox[-1])}/accept",
        json={**_accept_body("nl_yes"), "newsletter_opt_in": True},
    )
    await _invite(client, staff, _email("nl_no"))
    no = await client.post(
        f"/public/invitation/{_token(outbox[-1])}/accept", json=_accept_body("nl_no")
    )

    yes_sub = (await client.get("/newsletter/subscription", headers=_auth(yes.json()))).json()
    no_sub = (await client.get("/newsletter/subscription", headers=_auth(no.json()))).json()
    assert (yes_sub["subscribed"], no_sub["subscribed"]) == (True, False)
    me = (await client.get("/user/me", headers=_auth(yes.json()))).json()
    assert await _consents(db_session, user_id=me["id"]) == [("opt_in", "invitation")]


# --- external subscribers: double opt-in ---


async def test_double_opt_in(client, db_session, outbox):
    email = _email("ext")

    resp = await client.post("/public/newsletter/subscribe", json={"email": email, "name": "Ext"})

    assert resp.status_code == 202
    row = (await db_session.execute(select(NewsletterSubscriber).where(NewsletterSubscriber.email == email))).scalar_one()
    assert row.status == "pending"
    assert [m["to"] for m in outbox] == [email]
    token = _token(outbox[0])
    assert row.confirm_token_hash != token

    confirmed = await client.get(f"/public/newsletter/confirm?token={token}")

    assert confirmed.status_code == 200
    await db_session.refresh(row)
    assert row.status == "active"
    assert await _consents(db_session, subscriber_id=row.id) == [("opt_in", "email_confirmation")]
    # Single use.
    assert (await client.get(f"/public/newsletter/confirm?token={token}")).status_code == 404


async def test_subscribing_never_reveals_a_known_address(client, db_session, outbox):
    email = _email("known")
    await client.post("/public/newsletter/subscribe", json={"email": email})
    await client.get(f"/public/newsletter/confirm?token={_token(outbox[-1])}")
    outbox.clear()

    again = await client.post("/public/newsletter/subscribe", json={"email": email})

    assert again.status_code == 202
    assert outbox == []  # already active: nothing sent, same answer


async def test_a_confirmation_link_expires_after_48_hours(client, db_session, outbox):
    email = _email("late")
    await client.post("/public/newsletter/subscribe", json={"email": email})
    row = (await db_session.execute(select(NewsletterSubscriber).where(NewsletterSubscriber.email == email))).scalar_one()
    row.confirm_sent_at = utcnow() - timedelta(hours=49)
    await db_session.commit()

    assert (await client.get(f"/public/newsletter/confirm?token={_token(outbox[-1])}")).status_code == 404


async def test_unconfirmed_subscribers_are_purged_after_7_days(db_session):
    now = utcnow()
    stale = NewsletterSubscriber(email=_email("stale"), status="pending", confirm_sent_at=now - timedelta(days=8))
    fresh = NewsletterSubscriber(email=_email("fresh"), status="pending", confirm_sent_at=now - timedelta(days=6))
    active = NewsletterSubscriber(email=_email("act"), status="active", confirm_sent_at=now - timedelta(days=30))
    db_session.add_all([stale, fresh, active])
    await db_session.commit()
    ids = [stale.id, fresh.id, active.id]

    assert worker_mod._pollers["purge_pending_subscribers"].every == timedelta(days=1)
    assert await purge_pending_subscribers(db_session, now=now) == 1

    left = (await db_session.execute(select(NewsletterSubscriber.id).where(NewsletterSubscriber.id.in_(ids)))).scalars().all()
    assert sorted(left) == sorted(ids[1:])


# --- unsubscribe links ---


async def test_one_click_unsubscribes_a_member(client, db_session):
    user, tokens = await _register_and_login(client, "oneclick")
    await client.put("/newsletter/subscription", json={"subscribed": True}, headers=_auth(tokens))
    token = unsubscribe_token(user_id=user["id"])

    resp = await client.post(
        f"/public/newsletter/unsubscribe?token={token}",
        content="List-Unsubscribe=One-Click",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert resp.status_code == 200
    assert await _consents(db_session, user_id=user["id"]) == [
        ("opt_in", "profile"), ("opt_out", "one_click"),
    ]
    # Repeating it is harmless and writes nothing.
    again = await client.post(f"/public/newsletter/unsubscribe?token={token}")
    assert again.status_code == 200
    assert len(await _consents(db_session, user_id=user["id"])) == 2


async def test_the_unsubscribe_page_deletes_an_external_subscriber(client, db_session, outbox):
    email = _email("leaver")
    await client.post("/public/newsletter/subscribe", json={"email": email})
    await client.get(f"/public/newsletter/confirm?token={_token(outbox[-1])}")
    row = (await db_session.execute(select(NewsletterSubscriber).where(NewsletterSubscriber.email == email))).scalar_one()
    sid = row.id

    resp = await client.post(f"/public/newsletter/unsubscribe?token={unsubscribe_token(subscriber_id=sid)}")

    assert resp.status_code == 200
    db_session.expunge_all()
    assert await db_session.get(NewsletterSubscriber, sid) is None
    assert await _consents(db_session, subscriber_id=sid) == []


@pytest.mark.parametrize(
    "token",
    ["nope", "u.1.deadbeef", "x.1.abc", "u.notanumber.abc"],
)
async def test_forged_unsubscribe_tokens_are_refused(client, token):
    resp = await client.post(f"/public/newsletter/unsubscribe?token={token}")
    assert resp.status_code == 404


def test_tokens_are_bound_to_their_recipient():
    a = unsubscribe_token(user_id=1)
    assert a != unsubscribe_token(user_id=2)
    assert a != unsubscribe_token(subscriber_id=1)
    sig = a.split(".")[2]
    assert unsubscribe_token(user_id=1) == a  # stable: links in old mails keep working
    assert f"u.2.{sig}" != unsubscribe_token(user_id=2)
    headers = unsubscribe_headers(a)
    assert headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert re.search(r"<https?://.+token=u\.1\.", headers["List-Unsubscribe"])


# --- subscriber admin ---


async def test_senders_list_and_delete_subscribers(client, db_session, outbox):
    email = _email("listed")
    await client.post("/public/newsletter/subscribe", json={"email": email, "name": "Listed Person"})
    comm, comm_tokens = await _register_and_login(client, "comm")
    await _grant(db_session, comm["id"], "communication")

    found = await client.get("/newsletter/subscribers/?q=listed", headers=_auth(comm_tokens))

    assert found.status_code == 200
    items = found.json()["items"]
    assert [i["email"] for i in items] == [email]
    sid = items[0]["id"]
    assert (await client.delete(f"/newsletter/subscribers/{sid}", headers=_auth(comm_tokens))).status_code == 204
    assert (await client.delete(f"/newsletter/subscribers/{sid}", headers=_auth(comm_tokens))).status_code == 404


async def test_staff_and_members_cannot_see_subscribers(client, db_session):
    _, staff = await _staff(client, db_session)
    _, member = await _register_and_login(client, "nl_member")
    for tokens in (staff, member):
        assert (await client.get("/newsletter/subscribers/", headers=_auth(tokens))).status_code == 403


# --- GDPR: export and erasure ---


async def test_consents_are_exported_and_erased(client, db_session):
    user, tokens = await _register_and_login(client, "nl_gdpr")
    await client.put("/newsletter/subscription", json={"subscribed": True}, headers=_auth(tokens))

    export = (await client.get("/user/me/export", headers=_auth(tokens))).json()
    [consent] = export["newsletter_consents"]
    assert (consent["action"], consent["source"]) == ("opt_in", "profile")
    assert consent["wording"] == NEWSLETTER_CONSENT_WORDING[CURRENT_WORDING]

    assert (await client.delete("/user/me", headers=_auth(tokens))).status_code in (200, 204)

    count = await db_session.scalar(
        select(func.count()).select_from(NewsletterConsent).where(NewsletterConsent.user_id == user["id"])
    )
    assert count == 0
