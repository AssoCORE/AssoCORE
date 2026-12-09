"""Third-party invoices and billing contacts (F10, #316): drafts, issue, paid by
hand or by link, cancel with a credit note, overdue, retention."""

from datetime import date, timedelta

from sqlalchemy import delete, select

from app.core import invoices, refunds
from app.core.worker import utcnow
from app.db.models import (
    BillingContact,
    Document,
    Payment,
    PaymentRefund,
    PaymentRequest,
    Setting,
)
from tests.test_documents import (  # noqa: F401  (fixtures)
    _deliver,
    files,
    identity,
    mails,
)
from tests.test_payments import _finance, _manual, stripe  # noqa: F401
from tests.test_polls import _user

TERMS = "Paiement à 30 jours. Pénalités de retard : 3 fois le taux légal. Indemnité forfaitaire de recouvrement : 40 €."
CONTACT = {
    "name": "Sponsor SA",
    "address": "2 avenue des Champs\n75008 Paris",
    "email": "compta@sponsor.example",
    "siret": "12345678901234",
    "vat_number": "FR12345678901",
}


async def _terms(db_session):
    for key, value in (
        ("invoice_payment_terms", TERMS),
        ("bank_iban", "FR76 3000 6000 0112 3456 7890 189"),
    ):
        if await db_session.get(Setting, key) is None:
            db_session.add(Setting(key=key, value=value))
    await db_session.commit()


async def _contact(client, h, **overrides) -> dict:
    resp = await client.post("/billing-contact/", json={**CONTACT, **overrides}, headers=h)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _draft(client, h, **overrides) -> dict:
    body = {
        "recipient_name": "Partenaire SARL",
        "recipient_address": "3 rue du Port\n13002 Marseille",
        "recipient_email": "partner@example.com",
        "due_at": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [
            {"label": "Stand au gala", "quantity": 2, "unit_cents": 15000},
            {"label": "Logo sur l'affiche", "quantity": 1, "unit_cents": 5000},
        ],
        **overrides,
    }
    resp = await client.post("/document/invoice", json=body, headers=h)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _issued(client, db_session, h, **overrides) -> dict:
    await _terms(db_session)
    draft = await _draft(client, h, **overrides)
    resp = await client.post(f"/document/{draft['id']}/issue", headers=h)
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- contacts ---


async def test_contacts_are_for_finance(client, db_session):
    _, member = await _user(client, db_session, prefix="inv_member")
    _, h = await _finance(client, db_session)
    assert (await client.get("/billing-contact/", headers=member)).status_code == 403

    c = await _contact(client, h)
    found = (await client.get("/billing-contact/", params={"q": "sponsor"}, headers=h)).json()
    assert c["id"] in {x["id"] for x in found["items"]}
    resp = await client.put(
        f"/billing-contact/{c['id']}", json={**CONTACT, "name": "Sponsor SAS"}, headers=h
    )
    assert resp.json()["name"] == "Sponsor SAS"
    bad = await client.post("/billing-contact/", json={**CONTACT, "siret": "12"}, headers=h)
    assert bad.status_code == 422


# --- drafts and issue ---


async def test_a_draft_is_edited_then_issued_and_frozen(client, db_session):
    _, h = await _finance(client, db_session)
    await _terms(db_session)
    c = await _contact(client, h)
    draft = await _draft(client, h, contact_id=c["id"], recipient_name=None)
    assert draft["status"] == "draft" and draft["number"] is None
    assert draft["recipient_name"] == "Sponsor SA" and draft["contact_id"] == c["id"]
    assert draft["total_cents"] == 35000

    resp = await client.put(
        f"/document/{draft['id']}",
        json={"contact_id": c["id"], "lines": [{"label": "Mécénat", "unit_cents": 50000}]},
        headers=h,
    )
    assert resp.json()["total_cents"] == 50000 and resp.json()["due_at"] is None
    # L441-9: no due date, no invoice.
    resp = await client.post(f"/document/{draft['id']}/issue", headers=h)
    assert resp.status_code == 409 and "due_at" in resp.json()["detail"]
    due = (date.today() + timedelta(days=30)).isoformat()
    await client.put(
        f"/document/{draft['id']}",
        json={
            "contact_id": c["id"],
            "due_at": due,
            "lines": [{"label": "Mécénat", "unit_cents": 50000}],
        },
        headers=h,
    )

    issued = (await client.post(f"/document/{draft['id']}/issue", headers=h)).json()
    assert issued["status"] == "issued" and issued["number"].startswith("F")
    doc = await db_session.get(Document, draft["id"])
    await db_session.refresh(doc)
    assert doc.snapshot["vat_number"] == "FR12345678901"
    assert doc.snapshot["association"]["invoice_payment_terms"] == TERMS
    contact = await db_session.get(BillingContact, c["id"])
    await db_session.refresh(contact)
    assert contact.last_invoiced_at is not None

    # Never edited, never deleted.
    put = await client.put(
        f"/document/{draft['id']}", json={"recipient_name": "X"}, headers=h
    )
    assert put.status_code == 409
    assert (await client.delete(f"/document/{draft['id']}", headers=h)).status_code == 409
    again = await client.post(f"/document/{draft['id']}/issue", headers=h)
    assert again.status_code == 409

    # Renaming the contact changes nothing issued.
    await client.put(f"/billing-contact/{c['id']}", json={**CONTACT, "name": "Autre"}, headers=h)
    shown = (await client.get(f"/document/{draft['id']}", headers=h)).json()
    assert shown["recipient_name"] == "Sponsor SA"


async def test_an_incomplete_identity_refuses_the_issue(client, db_session):
    _, h = await _finance(client, db_session)
    draft = await _draft(client, h)  # no payment terms set

    resp = await client.post(f"/document/{draft['id']}/issue", headers=h)

    assert resp.status_code == 409
    assert resp.json()["detail"]["missing"] == ["invoice_payment_terms"]
    doc = await db_session.get(Document, draft["id"])
    await db_session.refresh(doc)
    assert (doc.status, doc.number) == ("draft", None)


async def test_an_empty_draft_is_not_issued_and_drafts_are_deleted(client, db_session):
    _, h = await _finance(client, db_session)
    await _terms(db_session)
    draft = await _draft(client, h, lines=[])
    assert (await client.post(f"/document/{draft['id']}/issue", headers=h)).status_code == 409
    assert (await client.delete(f"/document/{draft['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/document/{draft['id']}", headers=h)).status_code == 404


async def test_drafts_are_finance_only(client, db_session):
    _, member = await _user(client, db_session, prefix="inv_m2")
    _, h = await _finance(client, db_session)
    draft = await _draft(client, h)
    assert (await client.get(f"/document/{draft['id']}", headers=member)).status_code == 404
    assert (await client.post("/document/invoice", json={"recipient_name": "X"}, headers=member)).status_code == 403
    listed = (await client.get("/document/", params={"status": "draft"}, headers=h)).json()
    assert draft["id"] in {d["id"] for d in listed["items"]}


# --- paid, canceled, overdue ---


async def test_mark_paid_records_an_invoice_payment(client, db_session):
    _, h = await _finance(client, db_session)
    inv = await _issued(client, db_session, h)

    resp = await client.post(
        f"/document/{inv['id']}/mark-paid",
        json={"method": "transfer", "paid_at": date.today().isoformat()},
        headers=h,
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "paid" and body["paid_at"] is not None
    payment = await db_session.get(Payment, body["payment_id"])
    await db_session.refresh(payment)
    payment_id = payment.id
    assert (payment.kind, payment.method, payment.amount_cents, payment.status) == (
        "invoice",
        "transfer",
        35000,
        "succeeded",
    )
    again = await client.post(
        f"/document/{inv['id']}/mark-paid",
        json={"paid_at": date.today().isoformat()},
        headers=h,
    )
    assert again.status_code == 409

    # Fully refunded, the invoice is unpaid again.
    await client.post(f"/payment/{payment_id}/refund", json={}, headers=h)
    shown = (await client.get(f"/document/{inv['id']}", headers=h)).json()
    assert shown["status"] == "issued"


async def test_a_payment_link_pays_the_invoice(client, db_session):
    _, h = await _finance(client, db_session)
    inv = await _issued(client, db_session, h)

    link = (await client.post(f"/document/{inv['id']}/payment-link", headers=h)).json()
    assert "/pay/" in link["url"]
    same = (await client.post(f"/document/{inv['id']}/payment-link", headers=h)).json()
    assert same["request_id"] == link["request_id"]
    r = await db_session.get(PaymentRequest, link["request_id"])
    await db_session.refresh(r)
    assert (r.amount_cents, r.audience, r.max_payments) == (35000, "public", 1)

    # The partner pays through it (recorded here by hand, as the webhook would).
    paid = await _manual(
        client, h, kind="request", request_id=r.id, amount_cents=None,
        payer_name="Partenaire SARL",
    )
    assert paid.status_code == 201, paid.text

    shown = (await client.get(f"/document/{inv['id']}", headers=h)).json()
    assert shown["status"] == "paid" and shown["payment_id"] == paid.json()["id"]
    await db_session.refresh(r)
    assert r.active is False


async def test_cancel_issues_a_credit_note_for_the_whole_invoice(client, db_session):
    _, h = await _finance(client, db_session)
    inv = await _issued(client, db_session, h)

    resp = await client.post(f"/document/{inv['id']}/cancel", headers=h)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "canceled" and body["number"] == inv["number"]
    assert (body["credited_cents"], body["credit_state"]) == (35000, "full")
    (note,) = body["credit_notes"]
    assert note["total_cents"] == -35000 and note["number"].startswith("A")
    assert (await client.post(f"/document/{inv['id']}/cancel", headers=h)).status_code == 409
    paid_after = await client.post(
        f"/document/{inv['id']}/mark-paid",
        json={"paid_at": date.today().isoformat()},
        headers=h,
    )
    assert paid_after.status_code == 409

    draft = await _draft(client, h)
    assert (await client.post(f"/document/{draft['id']}/cancel", headers=h)).status_code == 409


async def test_overdue_is_computed_on_read(client, db_session):
    _, h = await _finance(client, db_session)
    inv = await _issued(client, db_session, h, due_at=(date.today() - timedelta(days=1)).isoformat())
    assert inv["overdue"] is True
    on_time = await _issued(client, db_session, h)
    assert on_time["overdue"] is False


async def test_an_issued_invoice_is_mailed_with_its_terms(client, db_session, files, mails):
    _, h = await _finance(client, db_session)
    inv = await _issued(client, db_session, h)

    await _deliver(db_session)

    doc = await db_session.get(Document, inv["id"])
    pdf = files[doc.pdf_path]
    assert TERMS.encode() in pdf and b"FR76 3000" in pdf and b"Stand au gala" in pdf
    assert any(m["to"] == "partner@example.com" and inv["number"] in m["subject"] for m in mails)


# --- retention ---


async def test_old_drafts_and_unused_contacts_are_purged(client, db_session):
    _, h = await _finance(client, db_session)
    await _terms(db_session)
    used = await _contact(client, h, name="Used")
    unused = await _contact(client, h, name="Unused")
    in_draft = await _contact(client, h, name="In a draft")
    draft = await _draft(client, h, contact_id=in_draft["id"])
    inv = await _draft(client, h, contact_id=used["id"])
    await client.post(f"/document/{inv['id']}/issue", headers=h)

    later = utcnow() + timedelta(days=30 * 13)
    await invoices.purge_drafts(db_session, 12, now=later)
    await invoices.purge_contacts(db_session, 12, now=later)

    db_session.expire_all()
    assert await db_session.get(Document, draft["id"]) is None
    assert await db_session.get(Document, inv["id"]) is not None  # issued: kept
    assert await db_session.get(BillingContact, unused["id"]) is None
    # Used within the period counted from its last invoice: also gone 13 months later.
    assert await db_session.get(BillingContact, used["id"]) is None
    assert (await db_session.get(Document, inv["id"])).contact_id is None

    fresh = await _contact(client, h, name="Fresh")
    await invoices.purge_contacts(db_session, 12)
    assert await db_session.get(BillingContact, fresh["id"]) is not None


async def test_a_link_payment_after_the_invoice_is_settled_goes_back(client, db_session):
    _, h = await _finance(client, db_session)
    inv = await _issued(client, db_session, h)
    link = (await client.post(f"/document/{inv['id']}/payment-link", headers=h)).json()
    # A card checkout opened from the link, then the invoice was paid by transfer.
    await client.post(
        f"/document/{inv['id']}/mark-paid",
        json={"paid_at": date.today().isoformat()},
        headers=h,
    )
    late = Payment(
        kind="request",
        method="stripe",
        status="succeeded",
        amount_cents=35000,
        refunded_cents=0,
        request_id=link["request_id"],
        payer_name="Partenaire SARL",
        description="Facture",
        paid_at=utcnow(),
    )
    db_session.add(late)
    await db_session.flush()

    await invoices._paid(db_session, late)
    await db_session.commit()

    late_id = late.id
    assert await refunds.is_queued(db_session, late_id)
    shown = (await client.get(f"/document/{inv['id']}", headers=h)).json()
    assert shown["status"] == "paid" and shown["payment_id"] != late_id
    # The shared database: another module's refund worker would act on it.
    await db_session.execute(delete(PaymentRefund).where(PaymentRefund.payment_id == late_id))
    await db_session.execute(delete(Payment).where(Payment.id == late_id))
    await db_session.commit()


async def test_switching_to_typed_in_details_drops_the_contact(client, db_session):
    _, h = await _finance(client, db_session)
    c = await _contact(client, h)
    draft = await _draft(client, h, contact_id=c["id"], recipient_name=None)

    resp = await client.put(
        f"/document/{draft['id']}",
        json={"recipient_name": "Quelqu'un d'autre", "lines": []},
        headers=h,
    )

    body = resp.json()
    assert body["recipient_name"] == "Quelqu'un d'autre"
    assert (body["recipient_address"], body["recipient_email"], body["recipient_siret"]) == (
        None,
        None,
        None,
    )


async def test_an_invoice_total_is_capped(client, db_session):
    _, h = await _finance(client, db_session)
    resp = await client.post(
        "/document/invoice",
        json={
            "recipient_name": "Gros client",
            "lines": [{"label": "Tout", "quantity": 100_000, "unit_cents": 100_000_000}],
        },
        headers=h,
    )
    assert resp.status_code == 422


async def test_a_draft_edited_lately_is_kept(client, db_session):
    _, h = await _finance(client, db_session)
    draft = await _draft(client, h)
    later = utcnow() + timedelta(days=30 * 13)
    doc = await db_session.get(Document, draft["id"])
    doc.updated_at = later - timedelta(days=1)  # edited the day before
    await db_session.commit()

    await invoices.purge_drafts(db_session, 12, now=later)

    db_session.expire_all()
    assert await db_session.get(Document, draft["id"]) is not None
