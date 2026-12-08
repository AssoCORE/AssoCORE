"""Payment requests (F11, #310): to chosen members, or anyone with a public link."""

import json
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import payment_requests as rules
from app.core import payments, refunds
from app.core.stripe_client import FakeStripe, StripeUnavailable, set_stripe
from app.core.worker import utcnow
from app.db.models import (
    Notification,
    Payment,
    PaymentRefund,
    PaymentRequest,
    PaymentRequestTarget,
)
from tests.test_payments import SECRET, _sign
from tests.test_polls import _user


@pytest.fixture(autouse=True)
def stripe(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    fake = FakeStripe()
    set_stripe(fake)
    yield fake
    set_stripe(None)


async def _pay(client, url: str):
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


async def _people(client, db_session):
    treasurer, th = await _user(client, db_session, "treasurer", prefix="req_treas")
    member, mh = await _user(client, db_session, prefix="req_member")
    other, oh = await _user(client, db_session, prefix="req_other")
    return treasurer, th, member, mh, other, oh


async def _request(client, th, **body) -> dict:
    resp = await client.post(
        "/payment/request/",
        json={"title": f"Sortie {uuid4().hex[:6]}", **body},
        headers=th,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _mine(client, h) -> set[int]:
    page = await client.get("/payment/request/me", params={"limit": 200}, headers=h)
    return {r["id"] for r in page.json()["items"]}


async def test_a_members_request(client, db_session):
    _, th, member, mh, _, oh = await _people(client, db_session)
    r = await _request(
        client, th, audience="members", amount_cents=1200, user_ids=[member["id"]]
    )
    assert [t["member"]["id"] for t in r["targets"]] == [member["id"]]
    notes = (
        await db_session.execute(
            select(Notification.message).where(Notification.user_id == member["id"])
        )
    ).scalars()
    assert any("Paiement demandé" in m for m in notes)

    assert r["id"] in await _mine(client, mh)
    assert (
        await client.get(f"/payment/request/{r['id']}", headers=oh)
    ).status_code == 404
    assert (
        await client.post(f"/payment/request/{r['id']}/checkout", json={}, headers=oh)
    ).status_code == 404
    wrong = await client.post(
        f"/payment/request/{r['id']}/checkout", json={"amount_cents": 500}, headers=mh
    )
    assert wrong.status_code == 422
    seen = (await client.get(f"/payment/request/{r['id']}", headers=mh)).json()
    assert (seen["paid"], seen["targets"], seen["collected_cents"]) == (
        False,
        None,
        None,
    )

    url = (
        await client.post(f"/payment/request/{r['id']}/checkout", json={}, headers=mh)
    ).json()["url"]
    sid = await _pay(client, url)

    assert r["id"] not in await _mine(client, mh)
    detail = (await client.get(f"/payment/request/{r['id']}", headers=th)).json()
    assert (
        detail["targets"][0]["paid"],
        detail["collected_cents"],
        detail["payments_count"],
    ) == (True, 1200, 1)
    again = await client.post(
        f"/payment/request/{r['id']}/checkout", json={}, headers=mh
    )
    assert again.status_code == 409
    changed = await client.put(
        f"/payment/request/{r['id']}", json={"amount_cents": 1500}, headers=th
    )
    assert changed.status_code == 409
    assert (
        await client.delete(f"/payment/request/{r['id']}", headers=th)
    ).status_code == 409

    pid = await db_session.scalar(
        select(Payment.id).where(Payment.stripe_checkout_session_id == sid)
    )
    await client.post(f"/payment/{pid}/refund", json={}, headers=th)
    assert r["id"] in await _mine(client, mh)  # a full refund re-opens it


async def test_a_public_free_amount_link(client, db_session):
    _, th, _, _, _, _ = await _people(client, db_session)
    r = await _request(client, th, audience="public", max_payments=1)
    token = r["public_url"].rsplit("/", 1)[-1]

    shown = (await client.get(f"/public/pay/{token}")).json()
    assert (shown["amount_cents"], shown["open"]) == (None, True)
    payer = {"name": "Paul Public", "email": "paul@example.org"}
    assert (
        await client.post(f"/public/pay/{token}/checkout", json=payer)
    ).status_code == 422
    assert (
        await client.post(
            f"/public/pay/{token}/checkout", json={**payer, "amount_cents": 50}
        )
    ).status_code == 422
    resp = await client.post(
        f"/public/pay/{token}/checkout", json={**payer, "amount_cents": 4200}
    )
    assert resp.status_code == 200, resp.text
    # The only payment it wants is held by that checkout.
    full = await client.post(
        f"/public/pay/{token}/checkout", json={**payer, "amount_cents": 4200}
    )
    assert full.status_code == 409

    sid = await _pay(client, resp.json()["url"])
    pay = await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == sid)
    )
    assert (pay.user_id, pay.payer_name, pay.amount_cents) == (
        None,
        "Paul Public",
        4200,
    )
    assert (await client.get("/public/pay/unknown")).status_code == 404


async def _queued(db_session, sid) -> int | None:
    pid = await db_session.scalar(
        select(Payment.id).where(Payment.stripe_checkout_session_id == sid)
    )
    return await db_session.scalar(
        select(PaymentRefund.id).where(PaymentRefund.payment_id == pid)
    )


async def test_a_member_who_pays_twice_is_refunded_once(
    client, db_session, stripe, monkeypatch
):
    _, th, member, mh, _, _ = await _people(client, db_session)
    r = await _request(
        client, th, audience="members", amount_cents=800, user_ids=[member["id"]]
    )

    async def checkout():
        resp = await client.post(
            f"/payment/request/{r['id']}/checkout", json={}, headers=mh
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["url"]

    first = await checkout()
    second = await checkout()
    assert stripe.expired == [first.rsplit("/", 1)[-1]]

    async def unreachable(session_id):
        raise StripeUnavailable("down")

    # Expiring fails this time: the replaced checkout stays payable.
    monkeypatch.setattr(stripe, "expire_checkout_session", unreachable)
    third = await checkout()
    await _pay(client, third)
    old = await _pay(client, second)

    db_session.expire_all()
    assert await _queued(db_session, old)
    assert await _queued(db_session, third.rsplit("/", 1)[-1]) is None
    await refunds.run(db_session)
    db_session.expire_all()
    detail = (await client.get(f"/payment/request/{r['id']}", headers=th)).json()
    assert (detail["targets"][0]["paid"], detail["collected_cents"]) == (True, 800)
    told = (
        await db_session.execute(
            select(Notification.message).where(Notification.user_id == member["id"])
        )
    ).scalars()
    assert any("Paiement remboursé" in m for m in told)


async def test_an_expired_checkout_paid_once_full_is_refunded(client, db_session):
    _, th, _, _, _, _ = await _people(client, db_session)
    r = await _request(client, th, audience="public", max_payments=1, amount_cents=500)
    token = r["public_url"].rsplit("/", 1)[-1]
    payer = {"name": "Paul Public", "email": "paul@example.org"}

    async def checkout():
        resp = await client.post(f"/public/pay/{token}/checkout", json=payer)
        assert resp.status_code == 200, resp.text
        return resp.json()["url"]

    late = await checkout()
    await payments.expire_pending(db_session, now=utcnow() + timedelta(minutes=31))
    on_time = await _pay(client, await checkout())
    late = await _pay(client, late)

    db_session.expire_all()
    assert await _queued(db_session, on_time) is None
    assert await _queued(db_session, late)


async def test_closing_and_reopening(client, db_session):
    _, th, member, mh, _, _ = await _people(client, db_session)
    r = await _request(
        client, th, audience="members", amount_cents=500, user_ids=[member["id"]]
    )

    closed = await client.put(
        f"/payment/request/{r['id']}", json={"active": False}, headers=th
    )
    assert (closed.json()["open"], r["id"] in await _mine(client, mh)) == (False, False)
    assert (
        await client.post(f"/payment/request/{r['id']}/checkout", json={}, headers=mh)
    ).status_code == 409
    row = await db_session.get(PaymentRequest, r["id"])
    await db_session.refresh(row)
    assert row.closed_at is not None

    reopened = await client.put(
        f"/payment/request/{r['id']}", json={"active": True}, headers=th
    )
    assert reopened.json()["open"] is True


async def test_cash_for_a_request(client, db_session):
    _, th, member, _, other, _ = await _people(client, db_session)
    r = await _request(
        client, th, audience="members", amount_cents=800, user_ids=[member["id"]]
    )
    base = {
        "kind": "request",
        "method": "cash",
        "paid_at": utcnow().date().isoformat(),
        "request_id": r["id"],
    }

    refused = await client.post(
        "/payment/manual", json={**base, "user_id": other["id"]}, headers=th
    )
    ok = await client.post(
        "/payment/manual", json={**base, "user_id": member["id"]}, headers=th
    )

    assert refused.status_code == 422
    assert (ok.status_code, ok.json()["amount_cents"]) == (201, 800)
    detail = (await client.get(f"/payment/request/{r['id']}", headers=th)).json()
    assert detail["targets"][0]["paid"] is True


async def test_validation_and_rights(client, db_session):
    _, th, member, mh, _, _ = await _people(client, db_session)

    for body in (
        {"audience": "members"},
        {"audience": "public", "user_ids": [member["id"]]},
        {"audience": "members", "user_ids": [10**9]},
    ):
        resp = await client.post(
            "/payment/request/", json={"title": "x", **body}, headers=th
        )
        assert resp.status_code == 422, body
    assert (
        await client.post(
            "/payment/request/", json={"title": "x", "audience": "public"}, headers=mh
        )
    ).status_code == 403
    r = await _request(client, th, audience="public")
    assert (
        await client.delete(f"/payment/request/{r['id']}", headers=th)
    ).status_code == 204


async def test_closed_requests_are_purged_and_payments_stay(client, db_session):
    _, th, member, _, _, _ = await _people(client, db_session)
    r = await _request(
        client, th, audience="members", amount_cents=800, user_ids=[member["id"]]
    )
    paid = await client.post(
        "/payment/manual",
        json={
            "kind": "request",
            "method": "cash",
            "paid_at": utcnow().date().isoformat(),
            "request_id": r["id"],
            "user_id": member["id"],
        },
        headers=th,
    )
    await client.put(f"/payment/request/{r['id']}", json={"active": False}, headers=th)

    await rules.purge_closed(db_session, 12, now=utcnow() + timedelta(days=30 * 12 + 1))

    db_session.expire_all()
    assert await db_session.get(PaymentRequest, r["id"]) is None
    pay = await db_session.get(Payment, paid.json()["id"])
    assert (pay.request_id, pay.description) == (None, r["title"])


async def test_export_and_erasure(client, db_session):
    treasurer, th, member, mh, _, _ = await _people(client, db_session)
    r = await _request(
        client, th, audience="members", amount_cents=800, user_ids=[member["id"]]
    )

    data = (await client.get("/user/me/export", headers=mh)).json()["payment_requests"]
    assert data == [
        {
            "title": r["title"],
            "amount_cents": 800,
            "created_at": data[0]["created_at"],
            "paid": False,
        }
    ]

    assert (await client.delete("/user/me", headers=mh)).status_code == 204
    assert (await client.delete("/user/me", headers=th)).status_code == 204
    db_session.expire_all()
    assert (
        await db_session.scalar(
            select(PaymentRequestTarget).where(
                PaymentRequestTarget.request_id == r["id"]
            )
        )
        is None
    )
    row = await db_session.get(PaymentRequest, r["id"])
    assert row.created_by is None
