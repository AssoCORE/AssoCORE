"""Inventory and loans (F13, #283)."""

import io
from datetime import date, timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from app.core import inventory as rules
from app.core.worker import utcnow
from app.db.models import InventoryLoan, InventoryMovement, Notification
from tests.test_chat_attachments import files  # noqa: F401  (the fake app_files)
from tests.test_polls import _user

TODAY = date.today()


async def _item(client, h, **overrides) -> dict:
    body = {"name": "Projecteur", "kind": "equipment", "quantity": 3, **overrides}
    resp = await client.post("/inventory/", json=body, headers=h)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _loan(client, h, item, quantity=1, **extra):
    return await client.post(
        f"/inventory/{item['id']}/loan",
        json={
            "quantity": quantity,
            "from_date": TODAY.isoformat(),
            "due_at": (TODAY + timedelta(days=7)).isoformat(),
            **extra,
        },
        headers=h,
    )


async def _move(client, h, item, delta, reason="adjustment", **extra):
    return await client.post(
        f"/inventory/{item['id']}/movement",
        json={"delta": delta, "reason": reason, **extra},
        headers=h,
    )


async def _get(client, h, item) -> dict:
    return (await client.get(f"/inventory/{item['id']}", headers=h)).json()


async def _notes(db_session, user_id) -> list[Notification]:
    return (
        (
            await db_session.execute(
                select(Notification)
                .where(Notification.user_id == user_id)
                .order_by(Notification.id)
            )
        )
        .scalars()
        .all()
    )


async def _people(client, db_session):
    staff, staff_h = await _user(client, db_session, "staff", prefix="inv_staff")
    member, member_h = await _user(client, db_session, prefix="inv_member")
    return staff, staff_h, member, member_h


# --- items and stock ---


async def test_everyone_reads_managers_manage(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    item = await _item(client, staff_h)

    assert (item["quantity"], item["available"], item["loanable"]) == (3, 3, True)
    assert [m["reason"] for m in item["movements"]] == ["adjustment"]
    seen = await _get(client, member_h, item)
    assert (seen["available"], seen["movements"]) == (3, None)
    listed = (
        await client.get("/inventory/", params={"q": "projec"}, headers=member_h)
    ).json()
    assert item["id"] in {i["id"] for i in listed["items"]}
    assert (
        await client.post(
            "/inventory/", json={"name": "x", "kind": "equipment"}, headers=member_h
        )
    ).status_code == 403
    assert (await _move(client, member_h, item, 1)).status_code == 403


async def test_consumables_are_not_lent(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    paper = await _item(client, staff_h, name="Papier", kind="consumable", quantity=10)

    assert paper["loanable"] is False
    assert (await _loan(client, member_h, paper)).status_code == 422
    bad = await client.post(
        "/inventory/",
        json={"name": "x", "kind": "consumable", "loanable": True},
        headers=staff_h,
    )
    assert bad.status_code == 422


async def test_movements_explain_the_quantity(client, db_session):
    _, staff_h, _, _ = await _people(client, db_session)
    item = await _item(client, staff_h, kind="consumable", name="Gobelets", quantity=10)

    assert (await _move(client, staff_h, item, 5, "purchase")).status_code == 201
    used = await _move(client, staff_h, item, -4, "use")
    assert used.json()["quantity"] == 11
    assert (await _move(client, staff_h, item, -1, "purchase")).status_code == 422
    assert (await _move(client, staff_h, item, 1, "use")).status_code == 422
    assert (await _move(client, staff_h, item, 0)).status_code == 422
    assert (await _move(client, staff_h, item, -12, "loss")).status_code == 409
    assert [m["delta"] for m in used.json()["movements"]] == [-4, 5, 10]


async def test_cannot_go_below_what_is_reserved(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    item = await _item(client, staff_h, quantity=2)
    loan = (await _loan(client, member_h, item, 2)).json()
    await client.post(f"/inventory/loan/{loan['id']}/approve", json={}, headers=staff_h)

    assert (await _move(client, staff_h, item, -1, "loss")).status_code == 409
    assert (
        await client.post(f"/inventory/{item['id']}/archive", headers=staff_h)
    ).status_code == 409


async def test_purchase_links_to_a_paid_expense_only(client, db_session):
    _, staff_h, _, _ = await _people(client, db_session)
    item = await _item(client, staff_h)

    resp = await _move(client, staff_h, item, 1, "purchase", expense_id=999999)

    assert resp.status_code == 422


async def test_low_stock_alert_once_and_rearms(client, db_session):
    staff, staff_h, _, _ = await _people(client, db_session)
    item = await _item(
        client,
        staff_h,
        name="Café",
        kind="consumable",
        quantity=10,
        low_stock_threshold=3,
        responsible_id=staff["id"],
    )

    await _move(client, staff_h, item, -7, "use")  # 3: at the threshold
    await _move(client, staff_h, item, -1, "use")  # 2: no second alert
    alerts = [n for n in await _notes(db_session, staff["id"]) if "Café" in n.message]
    assert len(alerts) == 1
    assert alerts[0].link == f"/inventory?item={item['id']}"
    low = (
        await client.get("/inventory/", params={"low_stock": True}, headers=staff_h)
    ).json()
    assert item["id"] in {i["id"] for i in low["items"]}

    await _move(client, staff_h, item, 5, "purchase")  # 7: re-armed
    await _move(client, staff_h, item, -5, "use")  # 2 again: alerted again
    alerts = [n for n in await _notes(db_session, staff["id"]) if "Café" in n.message]
    assert len(alerts) == 2


async def test_photo_is_stripped(client, db_session, files):
    _, staff_h, _, member_h = await _people(client, db_session)
    item = await _item(client, staff_h)
    img = Image.new("RGB", (8, 8), "blue")
    exif = Image.Exif()
    exif[0x8825] = {2: (48.0, 51.0, 24.0), 1: "N"}
    raw = io.BytesIO()
    img.save(raw, "JPEG", exif=exif)

    resp = await client.post(
        f"/inventory/{item['id']}/photo",
        files={"file": ("p.jpg", raw.getvalue(), "image/jpeg")},
        headers=staff_h,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["has_photo"] is True
    got = await client.get(f"/inventory/{item['id']}/photo", headers=member_h)
    assert got.status_code == 200
    assert got.headers["content-type"] == "image/webp"
    assert not Image.open(io.BytesIO(got.content)).getexif()



async def _relocate(client, h, item, quantity, location):
    return await client.post(
        f"/inventory/{item['id']}/move",
        json={"quantity": quantity, "location": location},
        headers=h,
    )


async def test_moving_everything_moves_the_item(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    item = await _item(client, staff_h, location="Local A")
    assert (await _relocate(client, member_h, item, 3, "Local B")).status_code == 403

    resp = await _relocate(client, staff_h, item, 3, "Local B")
    assert resp.status_code == 200, resp.text
    moved = resp.json()
    assert (moved["id"], moved["location"], moved["quantity"]) == (item["id"], "Local B", 3)
    assert (await _relocate(client, staff_h, item, 1, "Local B")).status_code == 422


async def test_moving_part_goes_to_the_same_item_there_or_a_copy(client, db_session):
    _, staff_h, _, _ = await _people(client, db_session)
    item = await _item(client, staff_h, name="Chaise", quantity=10, location="Local A")

    resp = await _relocate(client, staff_h, item, 4, "Local B")
    assert resp.status_code == 200, resp.text
    copy = resp.json()
    assert copy["id"] != item["id"]
    assert (copy["name"], copy["location"], copy["quantity"]) == ("Chaise", "Local B", 4)
    assert [(m["delta"], m["reason"], m["note"]) for m in copy["movements"]] == [
        (4, "move", "Depuis Local A")
    ]
    source = await _get(client, staff_h, item)
    assert source["quantity"] == 6
    assert (source["movements"][0]["delta"], source["movements"][0]["note"]) == (-4, "Vers Local B")

    again = (await _relocate(client, staff_h, item, 2, "Local B")).json()
    assert (again["id"], again["quantity"]) == (copy["id"], 6)


async def test_only_free_units_move(client, db_session):
    _, staff_h, _, _ = await _people(client, db_session)
    item = await _item(client, staff_h, quantity=3, location="Local A")
    loan = (await _loan(client, staff_h, item, 2)).json()
    await client.post(f"/inventory/loan/{loan['id']}/approve", json={}, headers=staff_h)
    assert (await _relocate(client, staff_h, item, 3, "Local B")).status_code == 409
    assert (await _relocate(client, staff_h, item, 1, "Local B")).status_code == 200
    # A move is not something to record by hand.
    assert (await _move(client, staff_h, item, 1, reason="move")).status_code == 422


async def test_deleting_an_item_waits_for_its_loans(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    item = await _item(client, staff_h)
    loan = (await _loan(client, member_h, item, 1)).json()
    url = f"/inventory/{item['id']}"
    assert (await client.delete(url, headers=member_h)).status_code == 403
    assert (await client.delete(url, headers=staff_h)).status_code == 409

    await client.post(f"/inventory/loan/{loan['id']}/cancel", json={}, headers=member_h)
    assert (await client.delete(url, headers=staff_h)).status_code == 204
    assert (await client.get(url, headers=staff_h)).status_code == 404

# --- loans ---


async def test_loan_lifecycle(client, db_session):
    staff, staff_h, member, member_h = await _people(client, db_session)
    item = await _item(client, staff_h, quantity=2, responsible_id=staff["id"])

    loan = (await _loan(client, member_h, item, 2)).json()
    assert (loan["status"], loan["is_mine"]) == ("requested", True)
    assert any(
        n.link == f"/inventory?loan={loan['id']}"
        for n in await _notes(db_session, staff["id"])
    )
    # Members can't decide.
    assert (
        await client.post(
            f"/inventory/loan/{loan['id']}/approve", json={}, headers=member_h
        )
    ).status_code == 403

    approved = await client.post(
        f"/inventory/loan/{loan['id']}/approve", json={}, headers=staff_h
    )
    assert approved.json()["status"] == "approved"
    assert (await _get(client, member_h, item))["available"] == 0
    out = await client.post(f"/inventory/loan/{loan['id']}/handout", headers=staff_h)
    assert out.json()["status"] == "out"

    back = await client.post(
        f"/inventory/loan/{loan['id']}/return",
        json={"returned_quantity": 1, "condition_note": "Câble abîmé"},
        headers=staff_h,
    )
    assert (back.json()["status"], back.json()["returned_quantity"]) == ("returned", 1)
    after = await _get(client, staff_h, item)
    assert (after["quantity"], after["available"]) == (1, 1)
    assert after["movements"][0]["reason"] == "loss"
    told = [n.message for n in await _notes(db_session, member["id"])]
    assert any("accepté" in m for m in told)


async def test_approval_checks_availability(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    _, other_h = await _user(client, db_session, prefix="inv_other")
    item = await _item(client, staff_h, quantity=1)
    first = (await _loan(client, member_h, item)).json()
    second = (await _loan(client, other_h, item)).json()

    await client.post(
        f"/inventory/loan/{first['id']}/approve", json={}, headers=staff_h
    )
    resp = await client.post(
        f"/inventory/loan/{second['id']}/approve", json={}, headers=staff_h
    )

    assert resp.status_code == 409
    rejected = await client.post(
        f"/inventory/loan/{second['id']}/reject", json={}, headers=staff_h
    )
    assert rejected.status_code == 422  # a reason is required
    rejected = await client.post(
        f"/inventory/loan/{second['id']}/reject",
        json={"decision_note": "Déjà prêté"},
        headers=staff_h,
    )
    assert rejected.json()["status"] == "rejected"


async def test_borrower_cancels_and_members_never_see_who_borrowed(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    _, other_h = await _user(client, db_session, prefix="inv_curious")
    item = await _item(client, staff_h)
    loan = (await _loan(client, member_h, item)).json()

    assert (
        await client.get(f"/inventory/loan/{loan['id']}", headers=other_h)
    ).status_code == 404
    theirs = (await client.get("/inventory/loan/", headers=other_h)).json()
    assert loan["id"] not in {x["id"] for x in theirs["items"]}
    managed = (
        await client.get(
            "/inventory/loan/", params={"item_id": item["id"]}, headers=staff_h
        )
    ).json()["items"][0]
    assert managed["borrower"]["username"].startswith("inv_member")

    assert (
        await client.post(f"/inventory/loan/{loan['id']}/cancel", headers=staff_h)
    ).status_code == 403
    canceled = await client.post(
        f"/inventory/loan/{loan['id']}/cancel", headers=member_h
    )
    assert canceled.json()["status"] == "canceled"


async def test_managers_lend_without_a_request(client, db_session):
    _, staff_h, _, member_h = await _people(client, db_session)
    item = await _item(client, staff_h, quantity=1)

    refused = await _loan(client, member_h, item, hand_out_now=True, borrower_name="X")
    assert refused.status_code == 403
    both = await _loan(client, staff_h, item, hand_out_now=True)
    assert both.status_code == 422
    resp = await _loan(
        client, staff_h, item, hand_out_now=True, borrower_name="BDE voisin"
    )

    assert resp.status_code == 201, resp.text
    assert (resp.json()["status"], resp.json()["borrower_name"]) == (
        "out",
        "BDE voisin",
    )
    assert (await _get(client, staff_h, item))["available"] == 0

    # Someone without an account keeps their name after the return, in case
    # the equipment came back damaged; retention detaches it later.
    back = await client.post(
        f"/inventory/loan/{resp.json()['id']}/return",
        json={"condition_note": "Câble abîmé"},
        headers=staff_h,
    )
    assert back.status_code == 200, back.text
    assert (back.json()["status"], back.json()["borrower_name"]) == (
        "returned",
        "BDE voisin",
    )


async def test_reminders_once(client, db_session):
    staff, staff_h, member, _ = await _people(client, db_session)
    item = await _item(client, staff_h, name="Enceinte", responsible_id=staff["id"])
    due = (
        await _loan(
            client,
            staff_h,
            item,
            hand_out_now=True,
            borrower_id=member["id"],
            due_at=(TODAY + timedelta(days=1)).isoformat(),
        )
    ).json()
    late = (
        await _loan(
            client,
            staff_h,
            item,
            hand_out_now=True,
            borrower_id=member["id"],
            from_date=(TODAY - timedelta(days=5)).isoformat(),
            due_at=(TODAY - timedelta(days=1)).isoformat(),
        )
    ).json()
    assert late["overdue"] is True

    await rules.remind_loans(db_session)
    await rules.remind_loans(db_session)

    mine = [
        n for n in await _notes(db_session, member["id"]) if "Enceinte" in n.message
    ]
    assert sorted(n.link for n in mine) == sorted(
        [f"/inventory?loan={due['id']}", f"/inventory?loan={late['id']}"]
    )
    managers = [
        n for n in await _notes(db_session, staff["id"]) if "retard" in n.message
    ]
    assert len(managers) == 1


# --- GDPR ---


async def test_export_and_erasure(client, db_session):
    staff, staff_h, member, member_h = await _people(client, db_session)
    item = await _item(client, staff_h, quantity=3)
    closed = (await _loan(client, member_h, item)).json()
    await client.post(f"/inventory/loan/{closed['id']}/cancel", headers=member_h)
    open_ = (await _loan(client, member_h, item)).json()
    await client.post(
        f"/inventory/loan/{open_['id']}/approve", json={}, headers=staff_h
    )
    asked = (await _loan(client, member_h, item)).json()

    data = (await client.get("/user/me/export", headers=member_h)).json()["inventory"]
    assert {loan["status"] for loan in data["loans"]} == {
        "canceled",
        "approved",
        "requested",
    }

    assert (await client.delete("/user/me", headers=member_h)).status_code == 204
    db_session.expire_all()
    name = f"{member['firstname']} {member['name']}"
    rows = {
        r.id: r
        for r in (
            await db_session.execute(
                select(InventoryLoan).where(
                    InventoryLoan.id.in_([closed["id"], open_["id"], asked["id"]])
                )
            )
        ).scalars()
    }
    assert (rows[closed["id"]].borrower_id, rows[closed["id"]].borrower_name) == (
        None,
        None,
    )
    assert (rows[open_["id"]].borrower_id, rows[open_["id"]].borrower_name) == (
        None,
        name,
    )
    assert (rows[asked["id"]].status, rows[asked["id"]].borrower_name) == (
        "canceled",
        None,
    )

    # The open loan loses the name once it closes.
    await client.post(f"/inventory/loan/{open_['id']}/handout", headers=staff_h)
    back = await client.post(
        f"/inventory/loan/{open_['id']}/return", json={}, headers=staff_h
    )
    assert back.json()["borrower_name"] is None

    assert (await client.delete("/user/me", headers=staff_h)).status_code == 204
    db_session.expire_all()
    authors = set(
        (
            await db_session.execute(
                select(InventoryMovement.user_id).where(
                    InventoryMovement.item_id == item["id"]
                )
            )
        ).scalars()
    )
    assert authors == {None}


async def test_retention_detaches_people(client, db_session):
    _, staff_h, member, member_h = await _people(client, db_session)
    item = await _item(client, staff_h)
    loan = (await _loan(client, member_h, item)).json()
    await client.post(f"/inventory/loan/{loan['id']}/cancel", headers=member_h)
    later = utcnow() + timedelta(days=30 * 12 + 1)

    await rules.detach_old_borrowers(db_session, 12, now=later)
    await rules.detach_old_movement_authors(
        db_session, 24, now=utcnow() + timedelta(days=30 * 24 + 1)
    )

    db_session.expire_all()
    row = await db_session.get(InventoryLoan, loan["id"])
    assert row.borrower_id is None
    moved = set(
        (
            await db_session.execute(
                select(InventoryMovement.user_id).where(
                    InventoryMovement.item_id == item["id"]
                )
            )
        ).scalars()
    )
    assert moved == {None}


@pytest.mark.parametrize("months", [0, 121])
async def test_retention_bounds(client, db_session, months):
    from tests.test_roles import _admin, _auth

    _, admin = await _admin(client, db_session, "inv_ret")
    resp = await client.put(
        "/settings/", json={"loan_retention_months": months}, headers=_auth(admin)
    )
    assert resp.status_code == 422
