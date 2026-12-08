"""Income, balance and the accountant export (F12, #275)."""

import csv
import io
from datetime import date

from tests.test_expenses import _category, _expense, _in, _receipt, _year
from tests.test_chat_attachments import files  # noqa: F401  (the fake app_files)
from tests.test_polls import _user


async def _setup(client, db_session):
    _, staff_h = await _user(client, db_session, "staff", prefix="inc_staff")
    _, treasurer_h = await _user(client, db_session, "treasurer", prefix="inc_treas")
    return staff_h, treasurer_h


async def _income(client, h, kind, amount, paid_at, **extra):
    body = {
        "kind": kind,
        "method": "transfer",
        "amount_cents": amount,
        "paid_at": paid_at,
        "payer_name": "=Sponsor SA",
        **extra,
    }
    resp = await client.post("/payment/manual", json=body, headers=h)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _paid_expense(client, staff_h, treasurer_h, category, year, amount):
    e = await _expense(
        client,
        staff_h,
        category,
        amount_cents=amount,
        spent_on=_in(year),
        title="-Câbles",
    )
    await client.post(
        f"/expense/{e['id']}/approve", json={"decision_note": "ok"}, headers=treasurer_h
    )
    await _receipt(client, staff_h, e)
    resp = await client.post(
        f"/expense/{e['id']}/mark-paid",
        json={"payment_reference": "VIR-9", "paid_at": date.today().isoformat()},
        headers=treasurer_h,
    )
    assert resp.status_code == 200, resp.text
    return e


async def test_income_and_balance_for_finance_only(client, db_session):
    staff_h, treasurer_h = await _setup(client, db_session)
    category = await _category(client, treasurer_h)
    year = date.today().year if date.today().month >= 9 else date.today().year - 1
    before = (
        await client.get(
            "/budget/summary", params={"fiscal_year": year}, headers=treasurer_h
        )
    ).json()
    sponsor = await _income(
        client, treasurer_h, "invoice", 50000, date.today().isoformat()
    )
    gift = await _income(
        client, treasurer_h, "donation", 2000, date.today().isoformat()
    )
    await client.post(
        f"/payment/{gift['id']}/refund", json={"amount_cents": 500}, headers=treasurer_h
    )
    await _paid_expense(client, staff_h, treasurer_h, category, year, 12000)

    body = (
        await client.get(
            "/budget/summary", params={"fiscal_year": year}, headers=treasurer_h
        )
    ).json()

    assert sponsor["description"] == "Facture — =Sponsor SA"
    assert body["income"]["invoice"] - before["income"].get("invoice", 0) == 50000
    assert body["income"]["donation"] - before["income"].get("donation", 0) == 1500
    assert body["income_total"] - before["income_total"] == 51500
    assert body["balance"] - before["balance"] == 51500 - 12000
    staff_view = (
        await client.get(
            "/budget/summary", params={"fiscal_year": year}, headers=staff_h
        )
    ).json()
    assert (staff_view["income"], staff_view["balance"]) == (None, None)


async def test_invoice_needs_a_payer(client, db_session):
    _, treasurer_h = await _setup(client, db_session)
    resp = await client.post(
        "/payment/manual",
        json={
            "kind": "invoice",
            "method": "transfer",
            "amount_cents": 100,
            "paid_at": date.today().isoformat(),
        },
        headers=treasurer_h,
    )
    assert resp.status_code == 422


async def test_accountant_export(client, db_session):
    staff_h, treasurer_h = await _setup(client, db_session)
    category = await _category(client, treasurer_h)
    year = _year()
    e = await _paid_expense(client, staff_h, treasurer_h, category, year, 4200)
    # The expense is filed under `year` by its date; income by its payment date.
    assert e["fiscal_year"] == year

    resp = await client.get(
        "/expense/export.csv", params={"fiscal_year": year}, headers=treasurer_h
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(resp.text)))
    assert len(rows) == 1
    row = rows[0]
    assert (row["type"], row["kind"], row["category"]) == (
        "expense",
        "purchase",
        category["name"],
    )
    # Text that a spreadsheet would run as a formula is quoted; amounts aren't.
    assert (row["label"], row["amount_eur"], row["net_eur"]) == (
        "'-Câbles",
        "42.00",
        "-42.00",
    )
    assert row["reference"] == "VIR-9"


async def test_export_lists_income_with_its_payer(client, db_session):
    _, treasurer_h = await _setup(client, db_session)
    paid = await _income(client, treasurer_h, "invoice", 7500, date.today().isoformat())

    rows = list(
        csv.DictReader(
            io.StringIO(
                (
                    await client.get(
                        "/expense/export.csv",
                        params={"fiscal_year": paid["fiscal_year"]},
                        headers=treasurer_h,
                    )
                ).text
            )
        )
    )

    mine = [r for r in rows if r["label"] == "Facture — =Sponsor SA"]
    assert mine and mine[-1]["counterparty"] == "'=Sponsor SA"
    assert (mine[-1]["type"], mine[-1]["net_eur"], mine[-1]["method"]) == (
        "income",
        "75.00",
        "transfer",
    )


async def test_export_is_for_finance(client, db_session):
    staff_h, _ = await _setup(client, db_session)
    assert (await client.get("/expense/export.csv", headers=staff_h)).status_code == 403
