"""Donations (F11, #307): public, no account, thanked by email."""

import json
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import donations
from app.core.stripe_client import FakeStripe, set_stripe
from app.core.worker import utcnow
from app.db.models import DonationMessage, Notification, Payment
from tests.test_payments import SECRET, _sign
from tests.test_polls import _user


@pytest.fixture(autouse=True)
def stripe(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    fake = FakeStripe()
    set_stripe(fake)
    yield fake
    set_stripe(None)


@pytest.fixture
def mails(monkeypatch):
    sent = []

    async def fake_send(to, subject, body, html=None, *, purpose="mail"):
        sent.append((to, subject, body, purpose))
        return True

    monkeypatch.setattr(donations, "send_mail", fake_send)
    return sent


async def _pay(client, url):
    sid = url.rsplit("/", 1)[-1]
    payload = json.dumps(
        {
            "id": f"evt_{uuid4().hex}",
            "object": "event",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": sid,
                    "mode": "payment",
                    "payment_status": "paid",
                    "payment_intent": f"pi_{uuid4().hex}",
                }
            },
        }
    )
    resp = await client.post(
        "/payment/webhook",
        content=payload,
        headers={"stripe-signature": _sign(payload)},
    )
    assert resp.status_code == 204
    return sid


DONOR = {"name": "Dora Donatrice", "email": "dora@example.org"}


async def test_a_public_donation(client, db_session, stripe, mails):
    treasurer, th = await _user(client, db_session, "treasurer", prefix="don_treas")

    resp = await client.post(
        "/public/donation/checkout",
        json={**DONOR, "amount_cents": 2500, "message": "Bravo !"},
    )
    assert resp.status_code == 200, resp.text
    sid = await _pay(client, resp.json()["url"])

    pay = await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == sid)
    )
    assert (pay.kind, pay.user_id, pay.payer_name, pay.status) == (
        "donation",
        None,
        "Dora Donatrice",
        "succeeded",
    )
    assert stripe.sessions[sid]["customer_email"] == "dora@example.org"
    assert [(m[0], m[3]) for m in mails] == [("dora@example.org", "donation_thanks")]
    assert "25,00 €" in mails[0][2]
    notes = (
        await db_session.execute(
            select(Notification.message).where(Notification.user_id == treasurer["id"])
        )
    ).scalars()
    assert any("Nouveau don : 25,00 €" in m for m in notes)
    shown = (await client.get(f"/payment/{pay.id}", headers=th)).json()
    assert shown["message"] == "Bravo !"


async def test_bounds_and_no_account_matching(client, db_session, mails):
    member, _ = await _user(client, db_session, prefix="don_member")

    low = await client.post(
        "/public/donation/checkout", json={**DONOR, "amount_cents": 50}
    )
    assert low.status_code == 422
    resp = await client.post(
        "/public/donation/checkout",
        json={"name": "Same Mail", "email": member["mail"], "amount_cents": 1000},
    )
    sid = await _pay(client, resp.json()["url"])
    pay = await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == sid)
    )
    assert pay.user_id is None


async def test_a_donation_by_hand_sends_nothing(client, db_session, mails):
    _, th = await _user(client, db_session, "treasurer", prefix="don_treas2")

    resp = await client.post(
        "/payment/manual",
        json={
            "kind": "donation",
            "method": "cheque",
            "amount_cents": 5000,
            "paid_at": utcnow().date().isoformat(),
            "payer_name": "Mécène",
            "payer_email": "m@example.org",
        },
        headers=th,
    )

    assert resp.status_code == 201
    assert mails == []


async def test_messages_are_purged(client, db_session, mails):
    resp = await client.post(
        "/public/donation/checkout",
        json={**DONOR, "amount_cents": 1000, "message": "Hello"},
    )
    sid = await _pay(client, resp.json()["url"])
    pid = await db_session.scalar(
        select(Payment.id).where(Payment.stripe_checkout_session_id == sid)
    )

    await donations.purge_messages(
        db_session, 12, now=utcnow() + timedelta(days=30 * 12 + 1)
    )

    db_session.expire_all()
    assert await db_session.get(DonationMessage, pid) is None
    assert await db_session.get(Payment, pid) is not None
