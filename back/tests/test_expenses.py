"""Expenses, receipts, categories, budgets and the spending summary (F12, #274)."""

import io
import itertools
from datetime import date, timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from app.core import expenses as rules
from app.core.worker import utcnow
from app.db.models import Expense, ExpenseReceipt, Notification
from tests.test_chat_attachments import files  # noqa: F401  (the fake app_files)
from tests.test_polls import _user

_n = itertools.count()

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (8, 8), "red")
    exif = Image.Exif()
    exif[0x8825] = {2: (48.0, 51.0, 24.0), 1: "N"}  # GPSInfo
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif)
    return out.getvalue()


def _year() -> int:
    """A fiscal year of its own per test: the database is shared."""
    return 1900 + next(_n)


def _in(year: int) -> str:
    """A day in fiscal `year` (September start)."""
    return date(year, 10, 1).isoformat()


async def _category(client, finance_h, name=None) -> dict:
    resp = await client.post(
        "/budget/category/", json={"name": name or f"Cat {next(_n)}"}, headers=finance_h
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _expense(client, headers, category, **overrides) -> dict:
    body = {
        "kind": "purchase",
        "category_id": category["id"],
        "title": "Rallonges",
        "reason": "Pour la salle",
        "amount_cents": 4200,
        **overrides,
    }
    resp = await client.post("/expense/", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _receipt(client, headers, expense, data=PDF, name="facture.pdf"):
    return await client.post(
        f"/expense/{expense['id']}/receipts",
        files={"file": (name, data, "application/octet-stream")},
        headers=headers,
    )


async def _setup(client, db_session):
    staff, staff_h = await _user(client, db_session, "staff", prefix="exp_staff")
    treasurer, treasurer_h = await _user(
        client, db_session, "treasurer", prefix="exp_treas"
    )
    category = await _category(client, treasurer_h)
    return staff, staff_h, treasurer, treasurer_h, category


async def _paid_at(client, headers, expense, **body):
    return await client.post(
        f"/expense/{expense['id']}/mark-paid",
        json={
            "payment_reference": "VIR-123",
            "paid_at": date.today().isoformat(),
            **body,
        },
        headers=headers,
    )


# --- submitting and seeing requests ---


async def test_staff_submits_and_the_treasurer_hears_of_it(client, db_session):
    staff, staff_h, treasurer, _, category = await _setup(client, db_session)

    e = await _expense(client, staff_h, category, spent_on="2027-03-15")

    assert (e["status"], e["kind"], e["fiscal_year"]) == ("pending", "purchase", 2026)
    assert e["requester"]["id"] == staff["id"]
    assert (e["can_edit"], e["can_decide"]) == (True, False)
    notes = (
        (
            await db_session.execute(
                select(Notification).where(Notification.user_id == treasurer["id"])
            )
        )
        .scalars()
        .all()
    )
    assert any(n.link == f"/budget?expense={e['id']}" for n in notes)


async def test_members_without_a_role_cannot_submit(client, db_session):
    _, member_h = await _user(client, db_session, prefix="exp_member")
    _, _, _, _, category = await _setup(client, db_session)

    resp = await client.post(
        "/expense/",
        json={
            "kind": "purchase",
            "category_id": category["id"],
            "title": "x",
            "reason": "y",
            "amount_cents": 1,
        },
        headers=member_h,
    )

    assert resp.status_code == 403
    assert (await client.get("/budget/summary", headers=member_h)).status_code == 403


async def test_submitters_see_their_own_finance_sees_all(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    _, other_h = await _user(client, db_session, "communication", prefix="exp_comm")
    mine = await _expense(client, staff_h, category)
    theirs = await _expense(client, other_h, category)

    own = (await client.get("/expense/", headers=staff_h)).json()
    assert {e["id"] for e in own["items"]} >= {mine["id"]}
    assert theirs["id"] not in {e["id"] for e in own["items"]}
    assert (
        await client.get(f"/expense/{theirs['id']}", headers=staff_h)
    ).status_code == 404

    every = (
        await client.get(
            "/expense/", params={"category_id": category["id"]}, headers=treasurer_h
        )
    ).json()
    assert {e["id"] for e in every["items"]} == {mine["id"], theirs["id"]}
    assert every["total"] == 2
    only_mine = (
        await client.get("/expense/", params={"mine": True}, headers=treasurer_h)
    ).json()
    assert only_mine["total"] == 0


async def test_requester_edits_while_pending_and_the_year_follows(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category, spent_on="2027-03-15")

    resp = await client.put(
        f"/expense/{e['id']}",
        json={"amount_cents": 5000, "spent_on": "2027-09-02"},
        headers=staff_h,
    )
    assert resp.status_code == 200, resp.text
    assert (resp.json()["amount_cents"], resp.json()["fiscal_year"]) == (5000, 2027)
    # Required fields can't be cleared.
    bad = await client.put(f"/expense/{e['id']}", json={"title": None}, headers=staff_h)
    assert bad.status_code == 422
    # The treasurer can't edit someone's request.
    other = await client.put(
        f"/expense/{e['id']}", json={"amount_cents": 1}, headers=treasurer_h
    )
    assert other.status_code == 403

    await client.post(
        f"/expense/{e['id']}/reject", json={"decision_note": "Non"}, headers=treasurer_h
    )
    late = await client.put(
        f"/expense/{e['id']}", json={"amount_cents": 1}, headers=staff_h
    )
    assert late.status_code == 409


async def test_requester_cancels_while_pending(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category)

    resp = await client.post(f"/expense/{e['id']}/cancel", headers=staff_h)

    assert resp.json()["status"] == "canceled"
    approve = await client.post(
        f"/expense/{e['id']}/approve", json={}, headers=treasurer_h
    )
    assert approve.status_code == 409


async def test_finance_cancels_an_approved_request_that_wont_be_paid(
    client, db_session
):
    staff, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    year = _year()
    e = await _expense(client, staff_h, category, amount_cents=4200, spent_on=_in(year))
    approve = await client.post(
        f"/expense/{e['id']}/approve",
        json={"decision_note": "Hors budget, accordé"},
        headers=treasurer_h,
    )
    assert approve.json()["status"] == "approved"

    by_requester = await client.post(f"/expense/{e['id']}/cancel", headers=staff_h)
    resp = await client.post(f"/expense/{e['id']}/cancel", headers=treasurer_h)

    assert by_requester.status_code == 403
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "canceled"
    summary = await client.get(
        "/budget/summary", params={"fiscal_year": year}, headers=treasurer_h
    )
    line = next(
        c for c in summary.json()["categories"] if c["category_id"] == category["id"]
    )
    assert line["committed"] == 0
    notes = await db_session.scalars(
        select(Notification).where(Notification.user_id == staff["id"])
    )
    assert any("annulée" in n.message for n in notes)
    again = await client.post(f"/expense/{e['id']}/cancel", headers=treasurer_h)
    assert again.status_code == 409


async def test_unknown_event_and_archived_category_refused(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    body = {
        "kind": "purchase",
        "category_id": category["id"],
        "title": "x",
        "reason": "y",
        "amount_cents": 1,
    }

    no_event = await client.post(
        "/expense/", json={**body, "event_id": 999999}, headers=staff_h
    )
    assert no_event.status_code == 422
    await client.put(
        f"/budget/category/{category['id']}",
        json={"archived": True},
        headers=treasurer_h,
    )
    archived = await client.post("/expense/", json=body, headers=staff_h)
    assert archived.status_code == 422


# --- deciding ---


async def test_staff_cannot_decide(client, db_session):
    _, staff_h, _, _, category = await _setup(client, db_session)
    _, other_staff_h = await _user(client, db_session, "staff", prefix="exp_staff2")
    e = await _expense(client, staff_h, category)

    resp = await client.post(
        f"/expense/{e['id']}/reject", json={"decision_note": "x"}, headers=other_staff_h
    )

    # They can't even see it.
    assert resp.status_code == 404


async def test_nobody_decides_their_own_request(client, db_session):
    _, _, treasurer, treasurer_h, category = await _setup(client, db_session)
    _, other_treasurer_h = await _user(client, db_session, "treasurer", prefix="exp_t2")
    year = _year()
    await client.put(
        f"/budget/{year}/{category['id']}",
        json={"allocated_cents": 100000},
        headers=treasurer_h,
    )
    e = await _expense(client, treasurer_h, category, spent_on=_in(year))
    assert e["can_decide"] is False

    own = await client.post(f"/expense/{e['id']}/approve", json={}, headers=treasurer_h)
    assert own.status_code == 403

    other = await client.post(
        f"/expense/{e['id']}/approve", json={}, headers=other_treasurer_h
    )
    assert other.status_code == 200, other.text
    assert other.json()["decided_by"]["id"] != treasurer["id"]


async def test_reject_needs_a_reason_and_tells_the_requester(client, db_session):
    staff, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category)

    assert (
        await client.post(f"/expense/{e['id']}/reject", json={}, headers=treasurer_h)
    ).status_code == 422
    resp = await client.post(
        f"/expense/{e['id']}/reject",
        json={"decision_note": "Hors budget"},
        headers=treasurer_h,
    )

    assert (resp.json()["status"], resp.json()["decision_note"]) == (
        "rejected",
        "Hors budget",
    )
    note = (
        (
            await db_session.execute(
                select(Notification)
                .where(Notification.user_id == staff["id"])
                .order_by(Notification.id.desc())
            )
        )
        .scalars()
        .first()
    )
    assert "refusée" in note.message
    assert note.link == f"/budget?expense={e['id']}"


async def test_over_budget_needs_a_note(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    year = _year()
    await client.put(
        f"/budget/{year}/{category['id']}",
        json={"allocated_cents": 10000},
        headers=treasurer_h,
    )
    first = await _expense(
        client, staff_h, category, amount_cents=6000, spent_on=_in(year)
    )
    second = await _expense(
        client, staff_h, category, amount_cents=6000, spent_on=_in(year)
    )
    ok = await client.post(
        f"/expense/{first['id']}/approve", json={}, headers=treasurer_h
    )
    assert ok.status_code == 200, ok.text

    over = await client.post(
        f"/expense/{second['id']}/approve", json={}, headers=treasurer_h
    )
    assert over.status_code == 422
    assert over.json()["detail"]["remaining_cents"] == 4000
    noted = await client.post(
        f"/expense/{second['id']}/approve",
        json={"decision_note": "Prioritaire"},
        headers=treasurer_h,
    )
    assert noted.status_code == 200


async def test_a_claim_needs_its_receipt_before_approval(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category, kind="reimbursement")

    bare = await client.post(
        f"/expense/{e['id']}/approve", json={"decision_note": "ok"}, headers=treasurer_h
    )
    assert bare.status_code == 422
    assert (await _receipt(client, staff_h, e)).status_code == 201
    resp = await client.post(
        f"/expense/{e['id']}/approve", json={"decision_note": "ok"}, headers=treasurer_h
    )
    assert resp.status_code == 200, resp.text


async def test_a_purchase_needs_its_invoice_before_paid(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category)
    await client.post(
        f"/expense/{e['id']}/approve", json={"decision_note": "ok"}, headers=treasurer_h
    )

    assert (await _paid_at(client, treasurer_h, e)).status_code == 422
    # The treasurer attaches the supplier invoice after approval.
    assert (await _receipt(client, treasurer_h, e)).status_code == 201
    resp = await _paid_at(client, treasurer_h, e)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["status"], body["payment_reference"]) == ("paid", "VIR-123")
    assert body["beneficiary_name"] is None


async def test_paying_a_claim_keeps_who_was_reimbursed(client, db_session):
    staff, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category, kind="reimbursement")
    await _receipt(client, staff_h, e)
    await client.post(
        f"/expense/{e['id']}/approve", json={"decision_note": "ok"}, headers=treasurer_h
    )

    future = await _paid_at(
        client, treasurer_h, e, paid_at=(date.today() + timedelta(days=1)).isoformat()
    )
    assert future.status_code == 422
    resp = await _paid_at(client, treasurer_h, e)

    assert resp.json()["beneficiary_name"] == f"{staff['firstname']} {staff['name']}"
    note = (
        (
            await db_session.execute(
                select(Notification)
                .where(Notification.user_id == staff["id"])
                .order_by(Notification.id.desc())
            )
        )
        .scalars()
        .first()
    )
    assert "remboursée" in note.message
    # Paid once.
    assert (await _paid_at(client, treasurer_h, e)).status_code == 409


# --- receipts ---


async def test_receipts_pdf_kept_photo_stripped(client, db_session, files):
    _, staff_h, _, _, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category)

    pdf = (await _receipt(client, staff_h, e)).json()
    photo = (await _receipt(client, staff_h, e, _jpeg_with_gps(), "ticket.jpg")).json()

    assert (pdf["content_type"], pdf["filename"]) == ("application/pdf", "facture.pdf")
    assert (photo["content_type"], photo["filename"]) == ("image/webp", "ticket.webp")
    stored = files[
        (
            await db_session.execute(
                select(ExpenseReceipt.nc_path).where(ExpenseReceipt.id == photo["id"])
            )
        ).scalar_one()
    ]
    assert not Image.open(io.BytesIO(stored)).getexif()
    path = (
        await db_session.execute(
            select(ExpenseReceipt.nc_path).where(ExpenseReceipt.id == pdf["id"])
        )
    ).scalar_one()
    assert path.startswith(f"AssoCORE/Expenses/{e['fiscal_year']}/{e['id']}/")

    resp = await client.get(f"/expense/receipt/{pdf['id']}", headers=staff_h)
    assert resp.status_code == 200
    assert resp.content == PDF
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-security-policy"] == "sandbox"
    assert resp.headers["content-disposition"].startswith("inline")


async def test_receipts_refused(client, db_session):
    _, staff_h, _, _, category = await _setup(client, db_session)
    _, stranger_h = await _user(client, db_session, "staff", prefix="exp_stranger")
    e = await _expense(client, staff_h, category)

    assert (await _receipt(client, staff_h, e, SVG, "x.svg")).status_code == 415
    assert (await _receipt(client, staff_h, e, b"")).status_code == 422
    big = PDF + b"0" * rules.RECEIPT_MAX_BYTES
    assert (await _receipt(client, staff_h, e, big)).status_code == 413
    assert (await _receipt(client, stranger_h, e)).status_code == 404
    for _ in range(rules.RECEIPTS_PER_EXPENSE):
        assert (await _receipt(client, staff_h, e)).status_code == 201
    assert (await _receipt(client, staff_h, e)).status_code == 409

    first = (await client.get(f"/expense/{e['id']}", headers=staff_h)).json()[
        "receipts"
    ][0]
    hidden = await client.get(f"/expense/receipt/{first['id']}", headers=stranger_h)
    assert hidden.status_code == 404


async def test_receipts_removable_only_while_pending(client, db_session, files):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category, kind="reimbursement")
    first = (await _receipt(client, staff_h, e)).json()
    second = (await _receipt(client, staff_h, e)).json()

    resp = await client.delete(f"/expense/receipt/{first['id']}", headers=staff_h)
    assert resp.status_code == 204
    assert len(files) == 1

    await client.post(
        f"/expense/{e['id']}/approve", json={"decision_note": "ok"}, headers=treasurer_h
    )
    late = await client.delete(f"/expense/receipt/{second['id']}", headers=staff_h)
    assert late.status_code == 409


# --- categories and budgets ---


async def test_categories_are_for_finance_to_manage(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)

    assert (
        await client.post("/budget/category/", json={"name": "x"}, headers=staff_h)
    ).status_code == 403
    dup = await client.post(
        "/budget/category/", json={"name": category["name"]}, headers=treasurer_h
    )
    assert dup.status_code == 409
    listed = (await client.get("/budget/category/", headers=staff_h)).json()
    assert category["id"] in {c["id"] for c in listed["items"]}

    unused = await _category(client, treasurer_h)
    assert (
        await client.delete(f"/budget/category/{unused['id']}", headers=treasurer_h)
    ).status_code == 204
    await _expense(client, staff_h, category)
    used = await client.delete(
        f"/budget/category/{category['id']}", headers=treasurer_h
    )
    assert used.status_code == 409


async def test_seeded_categories(db_session):
    from app.db.models import ExpenseCategory

    await rules.seed_categories(db_session)
    names = set((await db_session.execute(select(ExpenseCategory.name))).scalars())
    # Seeded only into an empty table: here, only if no other test created one.
    assert names


async def test_summary_per_category_and_in_total(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    year = _year()
    await client.put(
        f"/budget/{year}/{category['id']}",
        json={"allocated_cents": 100000},
        headers=treasurer_h,
    )
    approved = await _expense(
        client, staff_h, category, amount_cents=20000, spent_on=_in(year)
    )
    paid = await _expense(
        client, staff_h, category, amount_cents=30000, spent_on=_in(year)
    )
    await _expense(client, staff_h, category, amount_cents=99999, spent_on=_in(year))
    for e in (approved, paid):
        await client.post(f"/expense/{e['id']}/approve", json={}, headers=treasurer_h)
    await _receipt(client, staff_h, paid)
    await _paid_at(client, treasurer_h, paid)
    # Another year doesn't count.
    await _expense(client, staff_h, category, spent_on=_in(year + 1))

    resp = await client.get(
        "/budget/summary", params={"fiscal_year": year}, headers=staff_h
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    line = next(c for c in body["categories"] if c["category_id"] == category["id"])
    assert (line["allocated"], line["committed"], line["spent"], line["remaining"]) == (
        100000,
        20000,
        30000,
        50000,
    )
    assert body["total"]["allocated"] >= 100000
    assert body["fiscal_year"] == year


async def test_budget_needs_finance(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    year = _year()

    assert (
        await client.put(
            f"/budget/{year}/{category['id']}",
            json={"allocated_cents": 1},
            headers=staff_h,
        )
    ).status_code == 403
    assert (
        await client.put(
            f"/budget/{year}/{category['id']}",
            json={"allocated_cents": -1},
            headers=treasurer_h,
        )
    ).status_code == 422
    await client.put(
        f"/budget/{year}/{category['id']}",
        json={"allocated_cents": 500},
        headers=treasurer_h,
    )
    again = await client.put(
        f"/budget/{year}/{category['id']}",
        json={"allocated_cents": 700},
        headers=treasurer_h,
    )
    assert again.json()["allocated_cents"] == 700
    assert (
        await client.delete(f"/budget/{year}/{category['id']}", headers=treasurer_h)
    ).status_code == 204


# --- GDPR ---


async def test_export_lists_my_requests_and_receipt_names(client, db_session):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    e = await _expense(client, staff_h, category, kind="reimbursement")
    await _receipt(client, staff_h, e, name="ticket.pdf")
    await client.post(
        f"/expense/{e['id']}/reject", json={"decision_note": "Non"}, headers=treasurer_h
    )

    data = (await client.get("/user/me/export", headers=staff_h)).json()["expenses"]

    assert data == [
        {
            "kind": "reimbursement",
            "status": "rejected",
            "category": category["name"],
            "title": "Rallonges",
            "reason": "Pour la salle",
            "amount_cents": 4200,
            "spent_on": None,
            "event_id": None,
            "fiscal_year": e["fiscal_year"],
            "created_at": data[0]["created_at"],
            "decided_at": data[0]["decided_at"],
            "decision_note": "Non",
            "paid_at": None,
            "payment_reference": None,
            "beneficiary_name": None,
            "receipts": ["ticket.pdf"],
        }
    ]


async def test_erasure_keeps_only_the_accounting_records(client, db_session, files):
    staff, staff_h, treasurer, treasurer_h, category = await _setup(client, db_session)
    pending = await _expense(client, staff_h, category)
    await _receipt(client, staff_h, pending)
    approved_claim = await _expense(client, staff_h, category, kind="reimbursement")
    await _receipt(client, staff_h, approved_claim)
    paid = await _expense(client, staff_h, category, kind="reimbursement")
    await _receipt(client, staff_h, paid)
    for e in (approved_claim, paid):
        await client.post(
            f"/expense/{e['id']}/approve",
            json={"decision_note": "ok"},
            headers=treasurer_h,
        )
    await _paid_at(client, treasurer_h, paid)

    assert (await client.delete("/user/me", headers=staff_h)).status_code == 204
    db_session.expire_all()

    assert await db_session.get(Expense, pending["id"]) is None
    name = f"{staff['firstname']} {staff['name']}"
    for kept in (approved_claim, paid):
        row = await db_session.get(Expense, kept["id"])
        assert (row.requester_id, row.beneficiary_name) == (None, name)
    uploaders = set(
        (
            await db_session.execute(
                select(ExpenseReceipt.uploaded_by).where(
                    ExpenseReceipt.expense_id.in_([approved_claim["id"], paid["id"]])
                )
            )
        ).scalars()
    )
    assert uploaders == {None}
    # The deleted request's file goes at the next reconcile.
    await rules.reconcile_files(db_session)
    assert len(files) == 2

    # The treasurer leaving clears who decided, not the decisions.
    assert (await client.delete("/user/me", headers=treasurer_h)).status_code == 204
    db_session.expire_all()
    row = await db_session.get(Expense, paid["id"])
    assert (row.decided_by, row.status) == (None, "paid")


async def test_closed_requests_purged_after_their_retention(client, db_session, files):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    old = await _expense(client, staff_h, category)
    await _receipt(client, staff_h, old)
    recent = await _expense(client, staff_h, category)
    for e in (old, recent):
        await client.post(
            f"/expense/{e['id']}/reject",
            json={"decision_note": "x"},
            headers=treasurer_h,
        )
    row = await db_session.get(Expense, old["id"])
    row.decided_at = utcnow() - timedelta(days=30 * 12 + 1)
    await db_session.commit()

    assert await rules.purge_closed_requests(db_session, 12) >= 1

    db_session.expire_all()
    assert await db_session.get(Expense, old["id"]) is None
    assert await db_session.get(Expense, recent["id"]) is not None
    assert not files


async def test_paid_expenses_kept_ten_years_after_their_year(client, db_session, files):
    _, staff_h, _, treasurer_h, category = await _setup(client, db_session)
    year = _year()
    e = await _expense(client, staff_h, category, spent_on=_in(year))
    await client.post(
        f"/expense/{e['id']}/approve", json={"decision_note": "ok"}, headers=treasurer_h
    )
    await _receipt(client, staff_h, e)
    await _paid_at(client, treasurer_h, e)

    # Fiscal year `year` ends in `year + 1`: ten years later is `year + 11`.
    # (Other tests' older years may go here: the database is shared.)
    await rules.purge_accounting_records(db_session, 10, year + 10)
    db_session.expire_all()
    assert await db_session.get(Expense, e["id"]) is not None

    assert await rules.purge_accounting_records(db_session, 10, year + 11) >= 1
    db_session.expire_all()
    assert await db_session.get(Expense, e["id"]) is None
    assert not files


@pytest.mark.parametrize("years", [9, 31])
async def test_accounting_retention_bounds(client, db_session, years):
    from tests.test_roles import _admin, _auth

    _, admin = await _admin(client, db_session, "exp_ret")
    resp = await client.put(
        "/settings/", json={"accounting_retention_years": years}, headers=_auth(admin)
    )
    assert resp.status_code == 422
