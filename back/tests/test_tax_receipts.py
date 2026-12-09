"""Tax receipts for donations (F10, #316): off by default, asked on the donation
form with an address, issued next to the receipt, by hand for cash donations,
credited with the receipt on a refund."""

from datetime import timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core import donations
from app.core import documents as docs_rules
from app.core import tax_receipts
from app.core.worker import utcnow
from app.db.models import Document, DocumentReference, DonationTaxRequest, Payment, Setting
from tests.test_documents import (  # noqa: F401  (fixtures)
    REAL_HTML_TO_PDF,
    _deliver,
    _weasyprint_works,
    files,
    identity,
    mails,
)
from tests.test_donations import _pay
from tests.test_payments import _finance, _manual, stripe  # noqa: F401
from tests.test_roles import _admin, _auth

TAX = {
    "tax_receipt_category": "Œuvre ou organisme d'intérêt général",
    "tax_receipt_purpose": "Promouvoir la programmation auprès des étudiants",
    "tax_receipt_signatory_name": "Camille Trésorière",
    "tax_receipt_signatory_role": "Trésorière",
}
DONOR = {"name": "Dora Donatrice", "email": "dora@example.org"}
ADDRESS = "4 place du Marché\n69001 Lyon"


@pytest.fixture(autouse=True)
def no_thanks(monkeypatch):
    async def send(*args, **kwargs):
        return True

    monkeypatch.setattr(donations, "send_mail", send)


@pytest_asyncio.fixture
async def enabled(db_session):
    db_session.add(Setting(key="tax_receipts_enabled", value=True))
    for key, value in TAX.items():
        db_session.add(Setting(key=key, value=value))
    await db_session.commit()


async def _donate(client, db_session, **extra) -> Payment:
    resp = await client.post(
        "/public/donation/checkout", json={**DONOR, "amount_cents": 12345, **extra}
    )
    assert resp.status_code == 200, resp.text
    sid = await _pay(client, resp.json()["url"])
    db_session.expire_all()
    return await db_session.scalar(
        select(Payment).where(Payment.stripe_checkout_session_id == sid)
    )


async def _documents_of(db_session, payment_id: int) -> dict[str, Document]:
    rows = (
        await db_session.execute(select(Document).where(Document.payment_id == payment_id))
    ).scalars()
    return {d.type: d for d in rows}


# --- the donation form ---


async def test_off_by_default(client, db_session):
    assert (await client.get("/public/donation/options")).json() == {"tax_receipts": False}
    resp = await client.post(
        "/public/donation/checkout",
        json={**DONOR, "amount_cents": 2000, "tax_receipt": True, "address": ADDRESS},
    )
    assert resp.status_code == 422


async def test_on_only_once_printable(client, db_session):
    db_session.add(Setting(key="tax_receipts_enabled", value=True))
    await db_session.commit()
    # Turned on, but the CERFA's fields are missing.
    assert (await client.get("/public/donation/options")).json() == {"tax_receipts": False}


async def test_a_donation_with_a_request_gets_a_tax_receipt(client, db_session, enabled):
    assert (await client.get("/public/donation/options")).json() == {"tax_receipts": True}
    no_address = await client.post(
        "/public/donation/checkout",
        json={**DONOR, "amount_cents": 2000, "tax_receipt": True},
    )
    assert no_address.status_code == 422

    payment = await _donate(client, db_session, tax_receipt=True, address=ADDRESS)

    found = await _documents_of(db_session, payment.id)
    assert set(found) == {"receipt", "tax_receipt"}
    tax = found["tax_receipt"]
    assert tax.number.startswith("D") and tax.recipient_address == ADDRESS
    assert tax.recipient_email == "dora@example.org"
    donation = tax.snapshot["donation"]
    assert donation["amount_words"] == "cent vingt-trois euros et quarante-cinq centimes"
    assert (donation["article"], donation["method"]) == ("200", "Carte bancaire")
    assert tax.snapshot["association"]["tax_receipt_signatory_name"] == "Camille Trésorière"
    # The address lives in the document only.
    assert await db_session.get(DonationTaxRequest, payment.id) is None


async def test_a_company_deducts_under_238_bis(client, db_session, enabled):
    payment = await _donate(
        client, db_session, tax_receipt=True, address=ADDRESS, is_company=True
    )
    tax = (await _documents_of(db_session, payment.id))["tax_receipt"]
    assert tax.snapshot["donation"]["article"] == "238 bis"


async def test_without_a_request_no_tax_receipt_and_no_address(client, db_session, enabled):
    payment = await _donate(client, db_session, address=ADDRESS)
    assert set(await _documents_of(db_session, payment.id)) == {"receipt"}
    assert await db_session.get(DonationTaxRequest, payment.id) is None


# --- by hand ---


async def test_a_treasurer_issues_one_for_a_cash_donation(client, db_session, enabled):
    _, h = await _finance(client, db_session)
    pid = (await _manual(client, h)).json()["id"]

    resp = await client.post(
        f"/document/payment/{pid}/tax-receipt", json={"address": ADDRESS}, headers=h
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["type"] == "tax_receipt"
    tax = (await _documents_of(db_session, pid))["tax_receipt"]
    assert tax.snapshot["donation"]["method"] == "Remise d'espèces"

    again = await client.post(
        f"/document/payment/{pid}/tax-receipt", json={"address": ADDRESS}, headers=h
    )
    assert again.status_code == 409


async def test_by_hand_refused_when_off_or_incomplete(client, db_session):
    _, h = await _finance(client, db_session)
    pid = (await _manual(client, h)).json()["id"]
    off = await client.post(
        f"/document/payment/{pid}/tax-receipt", json={"address": ADDRESS}, headers=h
    )
    assert off.status_code == 409

    db_session.add(Setting(key="tax_receipts_enabled", value=True))
    await db_session.commit()
    incomplete = await client.post(
        f"/document/payment/{pid}/tax-receipt", json={"address": ADDRESS}, headers=h
    )
    assert incomplete.status_code == 409
    assert "tax_receipt_purpose" in incomplete.json()["detail"]["missing"]


async def test_only_donations_get_one(client, db_session, enabled):
    _, h = await _finance(client, db_session)
    pid = (await _manual(client, h, kind="invoice")).json()["id"]
    resp = await client.post(
        f"/document/payment/{pid}/tax-receipt", json={"address": ADDRESS}, headers=h
    )
    assert resp.status_code == 409


# --- refunds ---


async def test_a_refund_credits_both_receipts(client, db_session, enabled, mails):
    _, h = await _finance(client, db_session)
    payment = await _donate(client, db_session, tax_receipt=True, address=ADDRESS)
    found = await _documents_of(db_session, payment.id)
    ids = {found["receipt"].id, found["tax_receipt"].id}

    resp = await client.post(f"/payment/{payment.id}/refund", json={}, headers=h)
    assert resp.status_code == 200, resp.text

    refs = (
        await db_session.execute(
            select(DocumentReference.credit_note_id, DocumentReference.document_id).where(
                DocumentReference.document_id.in_(ids)
            )
        )
    ).all()
    assert {d for _, d in refs} == ids and len({n for n, _ in refs}) == 1
    note = await db_session.get(Document, refs[0][0])
    assert note.total_cents == -12345
    number = note.number

    await _deliver(db_session)
    (sent,) = [m for m in mails if number in m["subject"]]
    assert sent["to"] == "dora@example.org"
    assert "réduction d'impôt" in sent["body"]


# --- retention ---


async def test_addresses_of_unpaid_donations_are_purged(client, db_session, enabled):
    resp = await client.post(
        "/public/donation/checkout",
        json={**DONOR, "amount_cents": 2000, "tax_receipt": True, "address": ADDRESS},
    )
    assert resp.status_code == 200
    pending = await db_session.scalar(
        select(DonationTaxRequest).order_by(DonationTaxRequest.created_at.desc())
    )
    pid = pending.payment_id

    await tax_receipts.purge_requests(db_session, 30)
    assert await db_session.get(DonationTaxRequest, pid) is not None
    await tax_receipts.purge_requests(db_session, 30, now=utcnow() + timedelta(days=31))

    db_session.expire_all()
    assert await db_session.get(DonationTaxRequest, pid) is None


# --- the signature, and rendering ---


async def test_the_signature_is_an_admin_matter(client, db_session, files):
    from tests.test_settings import _png
    from tests.test_roles import _register_and_login

    _, admin = await _admin(client, db_session, "tax_sig_admin")
    _, member = await _register_and_login(client, "tax_sig_member")
    resp = await client.post(
        "/settings/signature",
        files={"file": ("sig.png", _png(), "image/png")},
        headers=_auth(admin),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["values"]["tax_receipt_signature_path"] in files
    assert (await client.get("/settings/signature", headers=_auth(member))).status_code == 403
    assert (await client.get("/settings/signature", headers=_auth(admin))).status_code == 200


def _sample() -> Document:
    return Document(
        type="tax_receipt",
        number="D2026-0007",
        fiscal_year=2026,
        status="issued",
        recipient_name="Dora Donatrice",
        total_cents=12345,
        issued_at=utcnow(),
        snapshot={
            "recipient": {"name": "Dora Donatrice", "address": ADDRESS, "siret": None},
            "lines": [{"label": "Don", "quantity": 1, "unit_cents": 12345, "total_cents": 12345}],
            "association": {
                **{k: None for k in docs_rules.IDENTITY_KEYS},
                "association_name": "Les Amis du Code",
                "association_address": "1 rue de la Paix\n75002 Paris",
                **TAX,
            },
            "donation": {
                "amount_words": tax_receipts.amount_in_words(12345),
                "date": "2026-10-03T00:00:00",
                "method": "Chèque",
                "form": "Déclaration de don manuel",
                "nature": "Numéraire",
                "article": "200",
                "is_company": False,
            },
        },
    )


def test_the_cerfa_prints_its_mentions():
    html = docs_rules.render_html(_sample(), signature="data:image/png;base64,AAAA")
    for text in (
        "D2026-0007",
        "cent vingt-trois euros et quarante-cinq centimes",
        "Article 200",
        "Déclaration de don manuel",
        "Numéraire",
        "Chèque",
        "Promouvoir la programmation",
        "Camille Trésorière, Trésorière",
        "03/10/2026",
        "data:image/png;base64,AAAA",
    ):
        assert text in html, text


@pytest.mark.skipif(not _weasyprint_works(), reason="WeasyPrint's libraries are missing")
def test_weasyprint_renders_a_tax_receipt():
    pdf = REAL_HTML_TO_PDF(docs_rules.render_html(_sample()))
    assert pdf.startswith(b"%PDF-")
