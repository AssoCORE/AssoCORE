"""Dues (F11, #292): plans, membership periods, one-off and subscription dues."""

import json
from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import dues
from app.core.finance import fiscal_year_containing
from app.core.stripe_client import FakeStripe, set_stripe
from app.core.worker import utcnow
from app.db.models import (
    FormerMemberWarning,
    Membership,
    MembershipPlan,
    Notification,
    Payment,
    StripeCustomer,
    StripeCustomerDeletion,
    Subscription,
    User,
)
from tests.test_payments import SECRET, _sign
from tests.test_polls import _user

TODAY = date.today()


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


async def _people(client, db_session):
    treasurer, th = await _user(client, db_session, "treasurer", prefix="dues_treas")
    member, mh = await _user(client, db_session, prefix="dues_member")
    return treasurer, th, member, mh


async def _plan(client, th, **overrides) -> dict:
    body = {"name": f"Adhésion {uuid4().hex[:6]}", "amount_cents": 2500, **overrides}
    resp = await client.post("/membership/plan/", json=body, headers=th)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _cash(client, th, member, plan, paid_at=TODAY):
    resp = await client.post(
        "/payment/manual",
        json={
            "kind": "dues",
            "method": "cash",
            "paid_at": paid_at.isoformat(),
            "user_id": member["id"],
            "plan_id": plan["id"],
        },
        headers=th,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _notes(db_session, user_id) -> list[Notification]:
    db_session.expire_all()
    return (
        (
            await db_session.execute(
                select(Notification).where(Notification.user_id == user_id)
            )
        )
        .scalars()
        .all()
    )


def _fy(day: date):
    return fiscal_year_containing(day, 9)


# --- periods ---


def test_add_months_clamps_to_the_month_end():
    assert dues.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert dues.add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert dues.add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)


def test_periods():
    fiscal = MembershipPlan(period="fiscal_year")
    assert dues.period_for(fiscal, date(2027, 3, 10), 9) == (
        date(2027, 3, 10),
        date(2027, 8, 31),
    )
    rolling = MembershipPlan(
        period="rolling", rolling_interval="month", rolling_count=6
    )
    assert dues.period_for(rolling, date(2027, 3, 10), 9) == (
        date(2027, 3, 10),
        date(2027, 9, 9),
    )


# --- plans ---


async def test_plans_crud_and_validation(client, db_session):
    _, th, _, mh = await _people(client, db_session)
    plan = await _plan(client, th)
    assert (plan["billing"], plan["period"], plan["active"]) == (
        "one_off",
        "fiscal_year",
        True,
    )

    assert (
        await client.post(
            "/membership/plan/", json={"name": "x", "amount_cents": 1}, headers=mh
        )
    ).status_code == 403
    for bad in (
        {"period": "rolling"},
        {"period": "fiscal_year", "rolling_interval": "month", "rolling_count": 1},
        {"period": "rolling", "rolling_interval": "year", "rolling_count": 4},
    ):
        resp = await client.post(
            "/membership/plan/",
            json={"name": "x", "amount_cents": 100, **bad},
            headers=th,
        )
        assert resp.status_code == 422, bad

    archived = await client.put(
        f"/membership/plan/{plan['id']}", json={"active": False}, headers=th
    )
    assert archived.json()["active"] is False
    seen = (
        await client.get("/membership/plan/", params={"limit": 200}, headers=mh)
    ).json()
    assert plan["id"] not in {p["id"] for p in seen["items"]}
    everything = (
        await client.get(
            "/membership/plan/",
            params={"include_archived": True, "limit": 200},
            headers=th,
        )
    ).json()
    assert plan["id"] in {p["id"] for p in everything["items"]}
    switched = await client.put(
        f"/membership/plan/{plan['id']}",
        json={"period": "rolling", "rolling_interval": "month", "rolling_count": 12},
        headers=th,
    )
    assert switched.status_code == 200
    back = await client.put(
        f"/membership/plan/{plan['id']}", json={"period": "fiscal_year"}, headers=th
    )
    assert back.json()["rolling_interval"] is None
    assert (
        await client.delete(f"/membership/plan/{plan['id']}", headers=th)
    ).status_code == 204


async def test_a_used_plan_is_archived_not_deleted(client, db_session):
    _, th, member, _ = await _people(client, db_session)
    plan = await _plan(client, th)
    await _cash(client, th, member, plan)

    resp = await client.delete(f"/membership/plan/{plan['id']}", headers=th)

    assert resp.status_code == 409


async def test_changing_what_is_billed_needs_a_new_price(client, db_session, stripe):
    _, th, _, mh = await _people(client, db_session)
    plan = await _plan(client, th, billing="both")
    await client.post(
        "/payment/dues/checkout",
        json={"plan_id": plan["id"], "mode": "subscription"},
        headers=mh,
    )
    row = await db_session.get(MembershipPlan, plan["id"])
    await db_session.refresh(row)
    assert row.stripe_recurring_price_id

    await client.put(
        f"/membership/plan/{plan['id']}", json={"description": "x"}, headers=th
    )
    await db_session.refresh(row)
    assert row.stripe_recurring_price_id
    await client.put(
        f"/membership/plan/{plan['id']}", json={"amount_cents": 3000}, headers=th
    )
    await db_session.refresh(row)
    assert row.stripe_recurring_price_id is None


# --- one-off dues ---


async def test_cash_dues_run_to_the_fiscal_year_end_and_renew_after(client, db_session):
    _, th, member, mh = await _people(client, db_session)
    plan = await _plan(client, th)

    first = await _cash(client, th, member, plan)
    assert first["amount_cents"] == 2500
    me = (await client.get("/membership/me", headers=mh)).json()
    assert me["up_to_date"] is True
    assert me["current"]["valid_until"] == _fy(TODAY).end.isoformat()

    await _cash(client, th, member, plan)  # renewing early: the next year
    me = (await client.get("/membership/me", headers=mh)).json()
    nxt = _fy(_fy(TODAY).end + timedelta(days=1))
    assert [p["valid_until"] for p in me["periods"]] == [
        nxt.end.isoformat(),
        _fy(TODAY).end.isoformat(),
    ]
    assert me["periods"][0]["valid_from"] == nxt.start.isoformat()

    refunded = await client.post(f"/payment/{first['id']}/refund", json={}, headers=th)
    assert refunded.json()["status"] == "refunded"
    me = (await client.get("/membership/me", headers=mh)).json()
    assert len(me["periods"]) == 1
    told = [n.message for n in await _notes(db_session, member["id"])]
    assert any("Cotisation enregistrée" in m for m in told)


async def test_manual_dues_need_a_member_and_a_plan(client, db_session):
    _, th, member, _ = await _people(client, db_session)
    base = {"kind": "dues", "method": "cash", "paid_at": TODAY.isoformat()}

    no_plan = await client.post(
        "/payment/manual", json={**base, "user_id": member["id"]}, headers=th
    )
    no_member = await client.post(
        "/payment/manual", json={**base, "payer_name": "X", "plan_id": 1}, headers=th
    )

    assert (no_plan.status_code, no_member.status_code) == (422, 422)


async def test_card_dues(client, db_session, stripe):
    _, th, _, mh = await _people(client, db_session)
    plan = await _plan(
        client, th, period="rolling", rolling_interval="month", rolling_count=6
    )

    resp = await client.post(
        "/payment/dues/checkout", json={"plan_id": plan["id"]}, headers=mh
    )
    assert resp.status_code == 200, resp.text
    sid = resp.json()["url"].rsplit("/", 1)[-1]
    assert stripe.sessions[sid]["amount_cents"] == 2500
    refused = await client.post(
        "/payment/dues/checkout",
        json={"plan_id": plan["id"], "mode": "subscription"},
        headers=mh,
    )
    assert refused.status_code == 422  # one_off only

    done = await _webhook(
        client,
        "checkout.session.completed",
        {
            "id": sid,
            "mode": "payment",
            "payment_status": "paid",
            "payment_intent": "pi_x",
        },
    )
    assert done.status_code == 204
    me = (await client.get("/membership/me", headers=mh)).json()
    assert (
        me["current"]["valid_until"]
        == (dues.add_months(TODAY, 6) - timedelta(days=1)).isoformat()
    )


# --- subscriptions ---


async def test_rolling_subscription(client, db_session, stripe):
    treasurer, th, member, mh = await _people(client, db_session)
    plan = await _plan(
        client,
        th,
        billing="subscription",
        period="rolling",
        rolling_interval="month",
        rolling_count=1,
    )
    resp = await client.post(
        "/payment/dues/checkout",
        json={"plan_id": plan["id"], "mode": "subscription"},
        headers=mh,
    )
    assert resp.status_code == 200, resp.text
    sid = resp.json()["url"].rsplit("/", 1)[-1]
    cid = stripe.sessions[sid]["customer_id"]
    assert stripe.customers[cid] == member["mail"]
    assert stripe.prices[stripe.sessions[sid]["price_id"]]["interval"] == "month"

    start = datetime.combine(TODAY, time(), timezone.utc)
    end = datetime.combine(dues.add_months(TODAY, 1), time(), timezone.utc)
    invoice = {
        "id": f"in_{uuid4().hex}",
        "customer": cid,
        "amount_paid": 2500,
        "parent": {"subscription_details": {"subscription": "sub_rolling"}},
        "lines": {
            "data": [
                {
                    "period": {
                        "start": int(start.timestamp()),
                        "end": int(end.timestamp()),
                    }
                }
            ]
        },
        "status_transitions": {"paid_at": int(start.timestamp())},
    }
    stripe.invoice_intents[invoice["id"]] = "pi_invoice"
    # The invoice can come before the Checkout's completion.
    assert (await _webhook(client, "invoice.paid", invoice)).status_code == 204
    assert (await _webhook(client, "invoice.paid", invoice)).status_code == 204
    await _webhook(
        client,
        "checkout.session.completed",
        {"id": sid, "mode": "subscription", "subscription": "sub_rolling"},
    )

    pays = (
        (
            await db_session.execute(
                select(Payment).where(Payment.stripe_invoice_id == invoice["id"])
            )
        )
        .scalars()
        .all()
    )
    assert [(p.status, p.stripe_payment_intent_id) for p in pays] == [
        ("succeeded", "pi_invoice")
    ]
    me = (await client.get("/membership/me", headers=mh)).json()
    assert me["current"]["by_subscription"] is True
    assert (
        me["current"]["valid_until"]
        == (dues.add_months(TODAY, 1) - timedelta(days=1)).isoformat()
    )
    assert me["subscription"]["status"] == "active"
    assert (
        me["subscription"]["current_period_end"] == end.replace(tzinfo=None).isoformat()
    )
    assert me["can_manage_billing"] is True
    again = await client.post(
        "/payment/dues/checkout",
        json={"plan_id": plan["id"], "mode": "subscription"},
        headers=mh,
    )
    assert again.status_code == 409

    failed = {**invoice, "id": f"in_{uuid4().hex}", "attempt_count": 1}
    await _webhook(client, "invoice.payment_failed", failed)
    await _webhook(client, "invoice.payment_failed", {**failed, "attempt_count": 2})
    assert (
        sum("échoué" in n.message for n in await _notes(db_session, member["id"])) == 1
    )
    assert (
        sum("Échec" in n.message for n in await _notes(db_session, treasurer["id"]))
        == 1
    )

    period_end = int((end + timedelta(days=31)).timestamp())
    await _webhook(
        client,
        "customer.subscription.updated",
        {
            "id": "sub_rolling",
            "status": "active",
            "cancel_at_period_end": True,
            "items": {"data": [{"current_period_end": period_end}]},
        },
    )
    me = (await client.get("/membership/me", headers=mh)).json()
    assert me["subscription"]["cancel_at_period_end"] is True
    # What the Customer Portal sends: a cancellation date, the old flag false.
    cancel_at = period_end - 86400
    await _webhook(
        client,
        "customer.subscription.updated",
        {
            "id": "sub_rolling",
            "status": "active",
            "cancel_at_period_end": False,
            "cancel_at": cancel_at,
            "items": {"data": [{"current_period_end": period_end}]},
        },
    )
    me = (await client.get("/membership/me", headers=mh)).json()
    assert me["subscription"]["cancel_at_period_end"] is True
    assert me["subscription"]["current_period_end"] == (
        datetime.fromtimestamp(cancel_at, timezone.utc).replace(tzinfo=None).isoformat()
    )
    await _webhook(
        client,
        "customer.subscription.deleted",
        {"id": "sub_rolling", "status": "canceled"},
    )
    me = (await client.get("/membership/me", headers=mh)).json()
    assert me["subscription"]["status"] == "canceled"

    portal = await client.post("/payment/portal", headers=mh)
    assert portal.json()["url"].endswith(cid)


async def test_fiscal_year_subscription_starts_at_the_next_fiscal_year(
    client, db_session, stripe
):
    _, th, member, mh = await _people(client, db_session)
    plan = await _plan(client, th, billing="both")

    resp = await client.post(
        "/payment/dues/checkout",
        json={"plan_id": plan["id"], "mode": "subscription"},
        headers=mh,
    )
    sid = resp.json()["url"].rsplit("/", 1)[-1]
    assert stripe.sessions[sid]["save_card"] is True
    assert stripe.sessions[sid]["amount_cents"] == 2500  # the whole first year now

    await _webhook(
        client,
        "checkout.session.completed",
        {
            "id": sid,
            "mode": "payment",
            "payment_status": "paid",
            "payment_intent": "pi_first",
        },
    )

    (created,) = stripe.subscriptions.values()
    anchor = datetime.combine(_fy(TODAY).end + timedelta(days=1), time(), timezone.utc)
    assert (created["anchor"], created["payment_intent_id"]) == (anchor, "pi_first")
    me = (await client.get("/membership/me", headers=mh)).json()
    assert me["current"]["valid_until"] == _fy(TODAY).end.isoformat()
    assert me["current"]["by_subscription"] is True
    assert me["subscription"]["status"] == "active"


async def test_invoices_nobody_knows(client, db_session, stripe):
    _, _, member, _ = await _people(client, db_session)
    db_session.add(
        StripeCustomer(user_id=member["id"], customer_id=f"cus_{uuid4().hex}")
    )
    await db_session.commit()
    known = (await db_session.get(StripeCustomer, member["id"])).customer_id
    base = {
        "amount_paid": 100,
        "parent": {"subscription_details": {"subscription": "sub_unknown"}},
    }

    stranger = await _webhook(
        client, "invoice.paid", {**base, "id": "in_a", "customer": "cus_nobody"}
    )
    early = await _webhook(
        client, "invoice.paid", {**base, "id": "in_b", "customer": known}
    )
    one_off = await _webhook(client, "invoice.paid", {"id": "in_c", "amount_paid": 100})

    assert (stranger.status_code, early.status_code, one_off.status_code) == (
        204,
        503,
        204,
    )


async def test_portal_needs_a_customer(client, db_session):
    _, _, _, mh = await _people(client, db_session)

    assert (await client.post("/payment/portal", headers=mh)).status_code == 404


# --- treasurer's view ---


async def test_who_is_up_to_date(client, db_session):
    _, th, member, mh = await _people(client, db_session)
    lapsed, _ = await _user(client, db_session, prefix="dues_lapsed")
    never, _ = await _user(client, db_session, prefix="dues_never")
    plan = await _plan(client, th)
    await _cash(client, th, member, plan)
    db_session.add(
        Membership(
            user_id=lapsed["id"],
            valid_from=date(2020, 9, 1),
            valid_until=date(2021, 8, 31),
        )
    )
    await db_session.commit()

    async def ids(status):
        page = await client.get(
            "/membership/",
            params={"status": status, "q": "dues_", "limit": 200},
            headers=th,
        )
        return {i["member"]["id"]: i for i in page.json()["items"]}

    assert member["id"] in await ids("up_to_date")
    assert (await ids("expired"))[lapsed["id"]]["valid_until"] == "2021-08-31"
    assert never["id"] in await ids("never")
    assert (await client.get("/membership/", headers=mh)).status_code == 403


# --- worker ---


async def test_renewal_reminder_once_and_not_after_renewing(client, db_session):
    _, _, member, _ = await _people(client, db_session)
    renewed, _ = await _user(client, db_session, prefix="dues_renewed")
    soon = TODAY + timedelta(days=10)
    db_session.add_all(
        [
            Membership(user_id=member["id"], valid_from=TODAY, valid_until=soon),
            Membership(user_id=renewed["id"], valid_from=TODAY, valid_until=soon),
            Membership(
                user_id=renewed["id"],
                valid_from=soon + timedelta(days=1),
                valid_until=soon + timedelta(days=365),
            ),
        ]
    )
    await db_session.commit()

    await dues.remind_renewals(db_session, 14)
    await dues.remind_renewals(db_session, 14)

    assert (
        sum("renouveler" in n.message for n in await _notes(db_session, member["id"]))
        == 1
    )
    assert not any(
        "renouveler" in n.message for n in await _notes(db_session, renewed["id"])
    )


async def test_former_members_are_warned_then_deleted(client, db_session):
    _, _, former, _ = await _people(client, db_session)
    staff, _ = await _user(client, db_session, "staff", prefix="dues_staff")
    back, _ = await _user(client, db_session, prefix="dues_back")
    old = TODAY - timedelta(days=30 * 36 - 10)  # deleted in 10 days
    for uid in (former["id"], staff["id"], back["id"]):
        db_session.add(
            Membership(
                user_id=uid, valid_from=old - timedelta(days=365), valid_until=old
            )
        )
    await db_session.commit()

    assert await dues.purge_former_members(db_session, 36) == 0
    warned = set(
        (await db_session.execute(select(FormerMemberWarning.user_id))).scalars()
    )
    assert {former["id"], back["id"]} <= warned and staff["id"] not in warned
    assert any("supprimé" in n.message for n in await _notes(db_session, former["id"]))

    db_session.add(
        Membership(
            user_id=back["id"], valid_from=TODAY, valid_until=TODAY + timedelta(days=30)
        )
    )
    await db_session.commit()
    later = utcnow() + timedelta(days=31)
    await dues.purge_former_members(db_session, 36, now=later)

    db_session.expire_all()
    assert await db_session.get(User, former["id"]) is None
    assert await db_session.get(User, back["id"]) is not None
    assert await db_session.get(FormerMemberWarning, back["id"]) is None
    assert await db_session.get(User, staff["id"]) is not None


async def test_stale_subscriptions_are_purged(client, db_session):
    _, _, member, _ = await _people(client, db_session)
    sub = Subscription(
        user_id=member["id"],
        status="incomplete",
        stripe_checkout_session_id=f"cs_{uuid4().hex}",
    )
    db_session.add(sub)
    await db_session.commit()

    await dues.purge_subscriptions(db_session, now=utcnow() + timedelta(days=5))

    db_session.expire_all()
    assert await db_session.get(Subscription, sub.id) is None


# --- GDPR ---


async def test_export_and_erasure(client, db_session, stripe):
    _, th, member, mh = await _people(client, db_session)
    plan = await _plan(client, th, billing="both")
    await _cash(client, th, member, plan)
    await client.post(
        "/payment/dues/checkout",
        json={"plan_id": plan["id"], "mode": "subscription"},
        headers=mh,
    )

    data = (await client.get("/user/me/export", headers=mh)).json()["memberships"]
    assert data["periods"][0]["plan"] == plan["name"]
    assert len(data["subscriptions"]) == 1
    cid = data["stripe_customer"]
    assert cid

    assert (await client.delete("/user/me", headers=mh)).status_code == 204
    db_session.expire_all()
    for model in (Membership, Subscription):
        left = await db_session.scalar(
            select(model.id).where(model.user_id == member["id"])
        )
        assert left is None
    assert await db_session.get(StripeCustomerDeletion, cid) is not None

    await dues.delete_stripe_customers(db_session)
    assert cid in stripe.deleted_customers
    db_session.expire_all()
    assert await db_session.get(StripeCustomerDeletion, cid) is None


@pytest.mark.parametrize("months", [11, 121])
async def test_former_member_retention_bounds(client, db_session, months):
    from tests.test_roles import _admin, _auth

    _, admin = await _admin(client, db_session, "dues_ret")
    resp = await client.put(
        "/settings/",
        json={"former_member_retention_months": months},
        headers=_auth(admin),
    )
    assert resp.status_code == 422


async def test_members_who_never_paid_are_warned_then_deleted(
    client, db_session, monkeypatch
):
    from app.db.models import MembershipClock

    _, th, never, nh = await _people(client, db_session)
    staff, _ = await _user(client, db_session, "staff", prefix="dues_nstaff")
    payer, _ = await _user(client, db_session, prefix="dues_npayer")
    await _plan(client, th)  # dues are in use

    await dues.purge_former_members(db_session, 36)
    clocks = {
        c.user_id: c.since
        for c in (await db_session.execute(select(MembershipClock))).scalars()
    }
    assert clocks[never["id"]] == TODAY and staff["id"] not in clocks
    export = (await client.get("/user/me/export", headers=nh)).json()["memberships"]
    assert export["no_membership_since"] == TODAY.isoformat()

    # Paying stops the clock.
    plan = await _plan(client, th)
    await _cash(client, th, payer, plan)
    await dues.purge_former_members(db_session, 36)
    db_session.expire_all()
    assert await db_session.get(MembershipClock, payer["id"]) is None

    # Only this account's clock is old enough to matter.
    row = await db_session.get(MembershipClock, never["id"])
    row.since = TODAY - timedelta(days=30 * 36 - 10)
    await db_session.commit()
    await dues.purge_former_members(db_session, 36)
    warning = await db_session.get(FormerMemberWarning, never["id"])
    assert warning is not None
    notes = [n.message for n in await _notes(db_session, never["id"])]
    assert any("aucune cotisation" in m for m in notes)

    await dues.purge_former_members(db_session, 36, now=utcnow() + timedelta(days=31))
    db_session.expire_all()
    assert await db_session.get(User, never["id"]) is None


async def test_without_dues_no_clock_runs(client, db_session, monkeypatch):
    from app.db.models import MembershipClock

    _, _, never, _ = await _people(client, db_session)
    db_session.add(
        MembershipClock(user_id=never["id"], since=TODAY - timedelta(days=5000))
    )
    await db_session.commit()
    real_scalar = db_session.scalar

    async def no_plans(stmt, *a, **kw):
        # The association has no plan: the probe for one finds nothing.
        if "membership_plans" in str(stmt) and "LIMIT" in str(stmt):
            return None
        return await real_scalar(stmt, *a, **kw)

    monkeypatch.setattr(db_session, "scalar", no_plans)
    await dues.start_clocks(db_session, TODAY)
    monkeypatch.undo()

    db_session.expire_all()
    assert await db_session.get(MembershipClock, never["id"]) is None
