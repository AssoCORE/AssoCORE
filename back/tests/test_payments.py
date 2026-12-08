"""Payments core (F11, #291): manual payments, refunds, the signed webhook."""

import hashlib
import hmac
import itertools
import json
import time
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core import payments as rules
from app.core.stripe_client import FakeStripe, set_stripe
from app.core.worker import utcnow
from app.db.models import Payment, StripeEvent
from tests.test_polls import _user

SECRET = "whsec_test"
_n = itertools.count(1)


@pytest.fixture(autouse=True)
def stripe(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    fake = FakeStripe()
    set_stripe(fake)
    yield fake
    set_stripe(None)


@pytest.fixture
def effects(monkeypatch):
    """A kind standing in for those features register (dues, tickets…): it
    records what fulfil, undo and the after-step did."""
    log: list[tuple[str, int]] = []

    async def apply(session, p):
        log.append(("apply", p.id))

    async def undo(session, p):
        log.append(("undo", p.id))

    async def after(session, p):
        log.append(("after", p.id))

    async def manual(session, t):
        return rules.Prepared(description="Cotisation", amount_cents=3000)

    monkeypatch.setitem(
        rules._kinds,
        "dues",
        rules.PaymentKind("dues", apply=apply, undo=undo, after=after, manual=manual),
    )
    return log


def _sign(payload: str, secret: str = SECRET, at: int | None = None) -> str:
    t = at if at is not None else int(time.time())
    sig = hmac.new(
        secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256
    ).hexdigest()
    return f"t={t},v1={sig}"


async def _webhook(client, type_: str, obj: dict, event_id: str | None = None, **kw):
    payload = json.dumps(
        {
            "id": event_id or f"evt_{next(_n)}",
            "object": "event",
            "type": type_,
            "data": {"object": obj},
        }
    )
    return await client.post(
        "/payment/webhook",
        content=payload,
        headers={
            "stripe-signature": kw.get("signature") or _sign(payload, at=kw.get("at"))
        },
    )


async def _finance(client, db_session):
    return await _user(client, db_session, "treasurer", prefix="pay_treas")


async def _manual(client, headers, **overrides):
    body = {
        "kind": "donation",
        "method": "cash",
        "amount_cents": 2000,
        "paid_at": date.today().isoformat(),
        "payer_name": "Jeanne Donatrice",
        **overrides,
    }
    return await client.post("/payment/manual", json=body, headers=headers)


async def _checkout(db_session, user_id=None, kind="dues", amount=3000) -> Payment:
    p = Payment(
        kind=kind,
        method="stripe",
        status="pending",
        amount_cents=amount,
        refunded_cents=0,
        user_id=user_id,
        description="Cotisation 2026",
    )
    db_session.add(p)
    url = await rules.start_checkout(
        db_session, p, success_path="/merci", cancel_path="/annule"
    )
    assert url.startswith("https://checkout.stripe.test/")
    return p


async def _complete(client, p: Payment, intent="pi_1", event_id=None):
    return await _webhook(
        client,
        "checkout.session.completed",
        {
            "id": p.stripe_checkout_session_id,
            "object": "checkout.session",
            "mode": "payment",
            "payment_status": "paid",
            "payment_intent": intent,
        },
        event_id=event_id,
    )


async def _reload(db_session, p_id) -> Payment:
    db_session.expire_all()
    return await db_session.get(Payment, p_id)


# --- manual payments ---


async def test_treasurer_records_a_cash_donation(client, db_session):
    treasurer, h = await _finance(client, db_session)

    resp = await _manual(client, h)

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert (body["status"], body["method"], body["kind"]) == (
        "succeeded",
        "cash",
        "donation",
    )
    assert (body["amount_cents"], body["payer_name"]) == (2000, "Jeanne Donatrice")
    assert body["recorded_by"]["id"] == treasurer["id"]
    assert body["fiscal_year"] is not None


async def test_only_finance_records_payments(client, db_session):
    _, staff = await _user(client, db_session, "staff", prefix="pay_staff")
    assert (await _manual(client, staff)).status_code == 403


@pytest.mark.parametrize(
    "overrides",
    [
        {"payer_name": None},  # nobody paid
        {"amount_cents": 50},  # under PAYMENT_MIN_CENTS
        {"amount_cents": None},
        {"paid_at": (date.today() + timedelta(days=1)).isoformat()},
        {"kind": "ticket"},  # no kind registered yet
        {"method": "stripe"},  # only the webhook makes card payments
        {"user_id": 999999},
    ],
)
async def test_manual_payment_refused(client, db_session, overrides):
    _, h = await _finance(client, db_session)
    assert (await _manual(client, h, **overrides)).status_code == 422


async def test_manual_payment_is_fulfilled_like_a_card_payment(
    client, db_session, effects
):
    member, _ = await _user(client, db_session, prefix="pay_member")
    _, h = await _finance(client, db_session)

    wrong = await _manual(client, h, kind="dues", user_id=member["id"], amount_cents=10)
    assert wrong.status_code == 422  # the plan sets the price
    resp = await _manual(
        client, h, kind="dues", user_id=member["id"], amount_cents=None, payer_name=None
    )

    assert resp.status_code == 201, resp.text
    pid = resp.json()["id"]
    assert resp.json()["amount_cents"] == 3000
    assert resp.json()["user"]["id"] == member["id"]
    assert effects == [("apply", pid), ("after", pid)]


# --- seeing payments ---


async def test_members_see_their_own_finance_sees_all(client, db_session, effects):
    member, member_h = await _user(client, db_session, prefix="pay_me")
    _, other_h = await _user(client, db_session, prefix="pay_other")
    _, h = await _finance(client, db_session)
    mine = (
        await _manual(client, h, kind="dues", user_id=member["id"], amount_cents=None)
    ).json()

    own = (await client.get("/payment/me", headers=member_h)).json()
    assert [p["id"] for p in own["items"]] == [mine["id"]]
    assert (
        await client.get(f"/payment/{mine['id']}", headers=member_h)
    ).status_code == 200
    assert (
        await client.get(f"/payment/{mine['id']}", headers=other_h)
    ).status_code == 404
    assert (await client.get("/payment/", headers=member_h)).status_code == 403

    every = (
        await client.get(
            "/payment/", params={"kind": "dues", "method": "cash"}, headers=h
        )
    ).json()
    assert mine["id"] in {p["id"] for p in every["items"]}


# --- refunds ---


async def test_full_refund_undoes_partial_does_not(client, db_session, effects):
    member, _ = await _user(client, db_session, prefix="pay_ref")
    _, h = await _finance(client, db_session)
    pid = (
        await _manual(client, h, kind="dues", user_id=member["id"], amount_cents=None)
    ).json()["id"]

    too_much = await client.post(
        f"/payment/{pid}/refund", json={"amount_cents": 3001}, headers=h
    )
    assert too_much.status_code == 422
    part = await client.post(
        f"/payment/{pid}/refund", json={"amount_cents": 1000}, headers=h
    )
    assert (part.json()["status"], part.json()["refunded_cents"]) == (
        "partially_refunded",
        1000,
    )
    assert ("undo", pid) not in effects

    rest = await client.post(f"/payment/{pid}/refund", json={}, headers=h)
    assert (rest.json()["status"], rest.json()["refunded_cents"]) == ("refunded", 3000)
    assert ("undo", pid) in effects
    again = await client.post(f"/payment/{pid}/refund", json={}, headers=h)
    assert again.status_code == 409


async def test_card_refund_goes_through_stripe(client, db_session, stripe):
    _, h = await _finance(client, db_session)
    p = await _checkout(db_session, kind="donation")
    pid = p.id
    await _complete(client, p, intent="pi_card")

    stripe.fail = True
    down = await client.post(f"/payment/{pid}/refund", json={}, headers=h)
    assert down.status_code == 503
    assert (await _reload(db_session, pid)).refunded_cents == 0

    stripe.fail = False
    resp = await client.post(
        f"/payment/{pid}/refund", json={"amount_cents": 500}, headers=h
    )
    assert resp.status_code == 200, resp.text
    assert stripe.refunds[-1]["payment_intent"] == "pi_card"
    assert stripe.refunds[-1]["amount"] == 500


# --- Checkout and the webhook ---


async def test_checkout_failure_leaves_nothing(db_session, stripe):
    stripe.fail = True
    label = f"Don {next(_n)}-{time.time_ns()}"
    p = Payment(
        kind="donation",
        method="stripe",
        status="pending",
        amount_cents=1000,
        refunded_cents=0,
        description=label,
    )
    db_session.add(p)

    with pytest.raises(Exception):
        await rules.start_checkout(db_session, p, success_path="/", cancel_path="/")

    count = await db_session.scalar(
        select(Payment.id).where(
            Payment.description == label, Payment.method == "stripe"
        )
    )
    assert count is None


async def test_webhook_refuses_a_bad_signature(client, monkeypatch):
    obj = {"id": "cs_x", "object": "checkout.session"}
    bad = await _webhook(
        client, "checkout.session.completed", obj, signature="t=1,v1=00"
    )
    assert bad.status_code == 400
    # Rightly signed, but an hour old: a replayed capture.
    stale = await _webhook(
        client, "checkout.session.completed", obj, at=int(time.time()) - 3600
    )
    assert stale.status_code == 400
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET")
    unset = await _webhook(client, "checkout.session.completed", obj)
    assert unset.status_code == 400


async def test_checkout_completed_succeeds_once(client, db_session, effects):
    member, _ = await _user(client, db_session, prefix="pay_card")
    p = await _checkout(db_session, user_id=member["id"])
    assert (p.status, p.expires_at is not None) == ("pending", True)

    resp = await _complete(client, p, event_id="evt_same")
    assert resp.status_code == 204, resp.text
    # Stripe redelivers the same event, and a second event for the session arrives.
    assert (await _complete(client, p, event_id="evt_same")).status_code == 204
    assert (await _complete(client, p)).status_code == 204

    row = await _reload(db_session, p.id)
    assert (row.status, row.stripe_payment_intent_id) == ("succeeded", "pi_1")
    assert effects == [("apply", p.id), ("after", p.id)]
    assert await db_session.get(StripeEvent, "evt_same") is not None


async def test_unknown_events_are_acknowledged(client):
    resp = await _webhook(client, "customer.created", {"id": "cus_1"})
    assert resp.status_code == 204


async def test_expired_checkout_cancels(client, db_session):
    p = await _checkout(db_session, kind="donation")

    await _webhook(
        client,
        "checkout.session.expired",
        {"id": p.stripe_checkout_session_id, "object": "checkout.session"},
    )

    assert (await _reload(db_session, p.id)).status == "canceled"


async def test_dashboard_refunds_are_reflected(client, db_session, effects):
    member, _ = await _user(client, db_session, prefix="pay_dash")
    _, h = await _finance(client, db_session)
    p = await _checkout(db_session, user_id=member["id"])
    await _complete(client, p, intent="pi_dash")

    charge = {"object": "charge", "payment_intent": "pi_dash", "amount_refunded": 1000}
    await _webhook(client, "charge.refunded", charge)
    row = await _reload(db_session, p.id)
    assert (row.status, row.refunded_cents) == ("partially_refunded", 1000)

    # A refund made here, then reported back by Stripe with the same total.
    await client.post(f"/payment/{p.id}/refund", json={}, headers=h)
    await _webhook(client, "charge.refunded", {**charge, "amount_refunded": 3000})
    row = await _reload(db_session, p.id)
    assert (row.status, row.refunded_cents) == ("refunded", 3000)
    assert effects.count(("undo", p.id)) == 1


# --- worker ---


async def test_unpaid_checkouts_expire_and_are_purged(client, db_session):
    p = await _checkout(db_session, kind="donation")
    p.expires_at = utcnow() - timedelta(minutes=1)
    await db_session.commit()

    assert await rules.expire_pending(db_session) >= 1
    assert (await _reload(db_session, p.id)).status == "canceled"

    await rules.purge_unpaid(db_session, 30)
    assert await _reload(db_session, p.id) is not None
    await rules.purge_unpaid(db_session, 30, now=utcnow() + timedelta(days=31))
    assert await _reload(db_session, p.id) is None


async def test_paid_ones_kept_ten_years_after_their_year(client, db_session):
    _, h = await _finance(client, db_session)
    pid = (await _manual(client, h)).json()["id"]
    year = (await _reload(db_session, pid)).fiscal_year

    await rules.purge_accounting_records(db_session, 10, year + 10)
    assert await _reload(db_session, pid) is not None
    await rules.purge_accounting_records(db_session, 10, year + 11)
    assert await _reload(db_session, pid) is None


async def test_stripe_events_forgotten_after_30_days(client, db_session):
    await _webhook(client, "customer.created", {"id": "cus_2"}, event_id="evt_old")

    await rules.purge_stripe_events(db_session, now=utcnow() + timedelta(days=31))

    db_session.expire_all()
    assert await db_session.get(StripeEvent, "evt_old") is None


# --- GDPR ---


async def test_export_and_erasure(client, db_session, effects):
    member, member_h = await _user(client, db_session, prefix="pay_gdpr")
    treasurer, h = await _finance(client, db_session)
    paid = (
        await _manual(
            client,
            h,
            kind="dues",
            user_id=member["id"],
            amount_cents=None,
            note="Espèces",
        )
    ).json()
    pending = await _checkout(db_session, user_id=member["id"])

    data = (await client.get("/user/me/export", headers=member_h)).json()["payments"]
    assert {d["status"] for d in data} == {"succeeded", "pending"}
    assert any(d["note"] == "Espèces" for d in data)
    assert all("recorded_by" not in d for d in data)

    assert (await client.delete("/user/me", headers=member_h)).status_code == 204
    assert await _reload(db_session, pending.id) is None
    row = await _reload(db_session, paid["id"])
    assert (row.user_id, row.payer_name) == (
        None,
        f"{member['firstname']} {member['name']}",
    )

    assert (await client.delete("/user/me", headers=h)).status_code == 204
    assert (await _reload(db_session, paid["id"])).recorded_by is None
