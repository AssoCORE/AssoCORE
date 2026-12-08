"""Paid event tickets (F11, #302): seats held by checkouts, expiry, cancellation refunds."""

import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import payments, refunds, tickets
from app.core.stripe_client import FakeStripe, StripeUnavailable, set_stripe
from app.core.worker import utcnow
from app.db.models import Notification, Payment, PaymentRefund
from tests.test_payments import SECRET, _sign
from tests.test_polls import _user


@pytest.fixture(autouse=True)
def stripe(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    fake = FakeStripe()
    set_stripe(fake)
    yield fake
    set_stripe(None)


async def _webhook(client, type_: str, obj: dict):
    payload = json.dumps(
        {
            "id": f"evt_{uuid4().hex}",
            "object": "event",
            "type": type_,
            "data": {"object": obj},
        }
    )
    return await client.post(
        "/payment/webhook",
        content=payload,
        headers={"stripe-signature": _sign(payload)},
    )


async def _paid_event(client, sh, limit=10, price=1500) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=7)
    resp = await client.post(
        "/event/",
        json={
            "title": f"Gala {uuid4().hex[:6]}",
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(hours=3)).isoformat(),
            "registrations_limits": limit,
        },
        headers=sh,
    )
    assert resp.status_code == 201, resp.text
    event = resp.json()
    priced = await client.put(
        f"/event/{event['id']}/price", json={"amount_cents": price}, headers=sh
    )
    assert priced.status_code == 200, priced.text
    return event


async def _buy(client, h, event) -> str:
    resp = await client.post(f"/event/{event['id']}/checkout", headers=h)
    assert resp.status_code == 200, resp.text
    return resp.json()["url"].rsplit("/", 1)[-1]


async def _pay(client, sid, intent="pi_t"):
    resp = await _webhook(
        client,
        "checkout.session.completed",
        {
            "id": sid,
            "mode": "payment",
            "payment_status": "paid",
            "payment_intent": f"{intent}_{uuid4().hex}",
        },
    )
    assert resp.status_code == 204


async def _event_view(client, h, event) -> dict:
    return (await client.get(f"/event/{event['id']}", headers=h)).json()


async def _people(client, db_session):
    _, sh = await _user(client, db_session, "staff", prefix="tix_staff")
    treasurer, th = await _user(client, db_session, "treasurer", prefix="tix_treas")
    member, mh = await _user(client, db_session, prefix="tix_member")
    return sh, treasurer, th, member, mh


async def test_a_paid_event_sells_tickets(client, db_session):
    sh, _, _, member, mh = await _people(client, db_session)
    event = await _paid_event(client, sh)

    assert (
        await client.post(f"/event/{event['id']}/register", headers=mh)
    ).status_code == 402
    assert (
        await client.put(
            f"/event/{event['id']}/price", json={"amount_cents": 100}, headers=mh
        )
    ).status_code == 403
    assert (await _event_view(client, mh, event))["price_cents"] == 1500

    sid = await _buy(client, mh, event)
    await _pay(client, sid)

    seen = await _event_view(client, mh, event)
    assert (seen["is_registered"], seen["registered_count"]) == (True, 1)
    pay = await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == sid)
    )
    assert (pay.kind, pay.amount_cents, pay.description) == (
        "ticket",
        1500,
        f"Billet — {event['title']}",
    )
    assert (
        await client.post(f"/event/{event['id']}/checkout", headers=mh)
    ).status_code == 409
    notes = (
        await db_session.execute(
            select(Notification.message).where(Notification.user_id == member["id"])
        )
    ).scalars()
    assert any("Billet confirmé" in m for m in notes)


async def test_a_checkout_holds_the_last_seat_until_it_expires(client, db_session):
    sh, _, _, _, mh = await _people(client, db_session)
    _, other = await _user(client, db_session, prefix="tix_other")
    event = await _paid_event(client, sh, limit=1)

    await _buy(client, mh, event)
    assert (await _event_view(client, other, event))["is_full"] is True
    assert (
        await client.post(f"/event/{event['id']}/checkout", headers=other)
    ).status_code == 409

    await payments.expire_pending(db_session, now=utcnow() + timedelta(minutes=31))
    assert (
        await client.post(f"/event/{event['id']}/checkout", headers=other)
    ).status_code == 200


async def test_buying_again_replaces_the_open_checkout(client, db_session, stripe):
    sh, _, _, _, mh = await _people(client, db_session)
    event = await _paid_event(client, sh, limit=1)

    first = await _buy(client, mh, event)
    await _buy(client, mh, event)

    assert stripe.expired == [first]


async def test_a_full_refund_unregisters(client, db_session):
    sh, _, th, _, mh = await _people(client, db_session)
    event = await _paid_event(client, sh)
    sid = await _buy(client, mh, event)
    await _pay(client, sid)
    pid = await db_session.scalar(
        select(Payment.id).where(Payment.stripe_checkout_session_id == sid)
    )

    resp = await client.post(f"/payment/{pid}/refund", json={}, headers=th)

    assert resp.status_code == 200, resp.text
    assert (await _event_view(client, mh, event))["is_registered"] is False


async def test_tickets_by_hand_and_the_ticket_list(client, db_session):
    sh, _, th, member, mh = await _people(client, db_session)
    event = await _paid_event(client, sh)

    cash = await client.post(
        "/payment/manual",
        json={
            "kind": "ticket",
            "method": "cash",
            "paid_at": utcnow().date().isoformat(),
            "user_id": member["id"],
            "event_id": event["id"],
        },
        headers=th,
    )
    assert cash.status_code == 201, cash.text
    assert cash.json()["amount_cents"] == 1500
    assert (await _event_view(client, mh, event))["is_registered"] is True

    listed = await client.get(f"/event/{event['id']}/tickets", headers=sh)
    assert [(t["member"]["id"], t["method"]) for t in listed.json()["items"]] == [
        (member["id"], "cash")
    ]
    assert (
        await client.get(f"/event/{event['id']}/tickets", headers=mh)
    ).status_code == 403
    assert (
        await client.delete(f"/event/{event['id']}/price", headers=sh)
    ).status_code == 409


async def test_cancelling_an_event_refunds_its_tickets(client, db_session, stripe):
    from tests.test_roles import _admin, _auth

    sh, treasurer, th, member, mh = await _people(client, db_session)
    _, other = await _user(client, db_session, prefix="tix_late")
    _, admin = await _admin(client, db_session, "tix_admin")
    event = await _paid_event(client, sh)
    sid = await _buy(client, mh, event)
    await _pay(client, sid)
    cash_buyer, _ = await _user(client, db_session, prefix="tix_cash")
    await client.post(
        "/payment/manual",
        json={
            "kind": "ticket",
            "method": "cash",
            "paid_at": utcnow().date().isoformat(),
            "user_id": cash_buyer["id"],
            "event_id": event["id"],
        },
        headers=th,
    )
    late = await _buy(client, other, event)

    assert (
        await client.delete(f"/event/{event['id']}", headers=_auth(admin))
    ).status_code == 204

    db_session.expire_all()
    card = await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == sid)
    )
    assert (card.event_id, card.description) == (None, f"Billet — {event['title']}")
    card_id = card.id
    assert await db_session.scalar(
        select(PaymentRefund).where(PaymentRefund.payment_id == card_id)
    )
    await refunds.run(db_session)
    db_session.expire_all()
    card = await db_session.get(Payment, card_id)
    assert card.status == "refunded"
    assert [r["amount"] for r in stripe.refunds] == [1500]
    told = (
        (
            await db_session.execute(
                select(Notification.message).where(Notification.user_id == member["id"])
            )
        )
        .scalars()
        .all()
    )
    assert any("will be refunded" in m for m in told)
    finance = (
        (
            await db_session.execute(
                select(Notification.message).where(
                    Notification.user_id == treasurer["id"]
                )
            )
        )
        .scalars()
        .all()
    )
    assert any("1 billet(s)" in m for m in finance)

    # The open checkout was canceled; paid anyway, it is refunded too.
    await _pay(client, late)
    db_session.expire_all()
    paid_late = await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == late)
    )
    assert paid_late.status == "succeeded"
    assert await db_session.scalar(
        select(PaymentRefund).where(PaymentRefund.payment_id == paid_late.id)
    )


async def test_a_failed_refund_is_retried(client, db_session, stripe):
    from tests.test_roles import _admin, _auth

    sh, _, _, _, mh = await _people(client, db_session)
    _, admin = await _admin(client, db_session, "tix_admin2")
    event = await _paid_event(client, sh)
    await _pay(client, await _buy(client, mh, event))
    await client.delete(f"/event/{event['id']}", headers=_auth(admin))
    stripe.fail = True

    await refunds.run(db_session)

    db_session.expire_all()
    rows = (
        (
            await db_session.execute(
                select(PaymentRefund).where(
                    PaymentRefund.status == "pending", PaymentRefund.attempts >= 1
                )
            )
        )
        .scalars()
        .all()
    )
    assert rows and all(r.run_at > utcnow() for r in rows)


async def _messages(db_session, user_id) -> list[str]:
    return list(
        (
            await db_session.execute(
                select(Notification.message).where(Notification.user_id == user_id)
            )
        ).scalars()
    )


async def test_an_old_checkout_paid_too_is_refunded_and_keeps_the_seat(
    client, db_session, stripe, monkeypatch
):
    sh, _, _, member, mh = await _people(client, db_session)
    event = await _paid_event(client, sh)
    old = await _buy(client, mh, event)

    async def unreachable(session_id):
        raise StripeUnavailable("down")

    # The old checkout can't be expired, so it stays payable.
    monkeypatch.setattr(stripe, "expire_checkout_session", unreachable)
    new = await _buy(client, mh, event)

    await _pay(client, new)
    await _pay(client, old)

    db_session.expire_all()
    old_id = await db_session.scalar(
        select(Payment.id).where(Payment.stripe_checkout_session_id == old)
    )
    assert await db_session.scalar(
        select(PaymentRefund).where(PaymentRefund.payment_id == old_id)
    )
    await refunds.run(db_session)
    db_session.expire_all()
    assert (await db_session.get(Payment, old_id)).status == "refunded"
    seen = await _event_view(client, mh, event)
    assert (seen["is_registered"], seen["registered_count"]) == (True, 1)
    told = await _messages(db_session, member["id"])
    assert sum("Billet confirmé" in m for m in told) == 1
    assert any("Paiement remboursé" in m for m in told)


async def test_an_expired_checkout_paid_once_the_event_filled_is_refunded(
    client, db_session, stripe
):
    sh, _, _, _, mh = await _people(client, db_session)
    _, other = await _user(client, db_session, prefix="tix_seat")
    event = await _paid_event(client, sh, limit=1)
    late = await _buy(client, mh, event)
    await payments.expire_pending(db_session, now=utcnow() + timedelta(minutes=31))
    await _pay(client, await _buy(client, other, event))

    await _pay(client, late)

    db_session.expire_all()
    paid_late = await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == late)
    )
    assert await db_session.scalar(
        select(PaymentRefund).where(PaymentRefund.payment_id == paid_late.id)
    )
    assert (await _event_view(client, mh, event))["is_registered"] is False
    assert (await _event_view(client, other, event))["registered_count"] == 1
