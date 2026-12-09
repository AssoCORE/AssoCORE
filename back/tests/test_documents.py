"""Documents (F10, #315): receipts from payments, credit notes from refunds,
gap-free numbering, delivery (render, store, mail), access, retention, GDPR."""

import importlib.util
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core import app_files, mail
from app.core import documents as rules
from app.core.finance import current_fiscal_year
from app.core.worker import utcnow
from app.db.models import (
    Document,
    DocumentCounter,
    DocumentDelivery,
    DocumentReference,
    Notification,
    Setting,
)
from tests.test_payments import _finance, _manual, stripe  # noqa: F401
from tests.test_polls import _user

# Before the fixture below replaces it.
REAL_HTML_TO_PDF = rules.html_to_pdf

IDENTITY = {
    "association_name": "Les Amis du Code",
    "association_address": "1 rue de la Paix\n75002 Paris",
}


@pytest_asyncio.fixture(autouse=True)
async def identity(db_session):
    # Other modules' payments queued theirs in the shared database: only this
    # test's documents are delivered.
    await db_session.execute(delete(DocumentDelivery))
    for key, value in IDENTITY.items():
        db_session.add(Setting(key=key, value=value))
    await db_session.commit()
    yield
    await db_session.rollback()
    await db_session.execute(delete(Setting))
    await db_session.commit()


@pytest.fixture(autouse=True)
def files(monkeypatch):
    """The admin Nextcloud as a dict, and WeasyPrint as the HTML itself."""
    store: dict[str, bytes] = {}

    async def put(path, data):
        store[path] = data

    async def get(path):
        return store[path]

    async def remove(path):
        store.pop(path, None)

    for name, fn in (("put", put), ("get", get), ("remove", remove)):
        monkeypatch.setattr(app_files, name, fn)
    monkeypatch.setattr(rules, "html_to_pdf", lambda html: b"%PDF " + html.encode())
    return store


class _Mails(list):
    """What was sent; `ok` is what the next sends answer."""

    ok = True


@pytest.fixture
def mails(monkeypatch):
    sent = _Mails()

    async def send(to, subject, body, html=None, *, purpose="mail", attachments=None):
        sent.append(
            {"to": to, "subject": subject, "body": body, "attachments": attachments}
        )
        return sent.ok

    monkeypatch.setattr(mail, "MAIL_ENABLED", True)
    monkeypatch.setattr(mail, "send_mail", send)
    return sent


async def _paid(client, db_session, h, member=None, **overrides):
    """A cash payment recorded by finance, and its receipt as plain values: the
    tests expire the session, and async can't reload an attribute lazily."""
    body = {"payer_name": "Jeanne Donatrice", **overrides}
    if member is not None:
        body.update(user_id=member["id"], payer_name=None)
    resp = await _manual(client, h, **body)
    assert resp.status_code == 201, resp.text
    pid = resp.json()["id"]
    db_session.expire_all()
    receipt = await db_session.scalar(
        select(Document).where(Document.payment_id == pid, Document.type == "receipt")
    )
    values = {c.key: getattr(receipt, c.key) for c in Document.__table__.columns}
    values["lines"] = [SimpleNamespace(quantity=ln.quantity, unit_cents=ln.unit_cents) for ln in receipt.lines]
    return pid, SimpleNamespace(**values)


async def _deliver(db_session) -> None:
    while await rules.deliver_pending(db_session):
        pass
    db_session.expire_all()


def _number_of(n: str) -> int:
    return int(n.split("-")[1])


# --- receipts ---


async def test_a_payment_gets_a_numbered_receipt(client, db_session):
    member, member_h = await _user(client, db_session, prefix="doc_member")
    _, h = await _finance(client, db_session)

    pid, receipt = await _paid(client, db_session, h, member, kind="donation")

    year = await current_fiscal_year(db_session)
    assert receipt.number.startswith(f"R{year}-")
    assert (receipt.status, receipt.fiscal_year, receipt.total_cents) == (
        "issued",
        year,
        2000,
    )
    assert receipt.recipient_user_id == member["id"]
    assert receipt.recipient_name == f"{member['firstname']} {member['name']}"
    assert receipt.recipient_email is None  # written to at their current address
    assert receipt.snapshot["association"]["association_name"] == "Les Amis du Code"
    assert [(ln.quantity, ln.unit_cents) for ln in receipt.lines] == [(1, 2000)]

    mine = (await client.get("/document/me", headers=member_h)).json()
    assert [d["id"] for d in mine["items"]] == [receipt.id]
    assert mine["items"][0]["has_pdf"] is False


async def test_numbers_follow_each_other_without_gaps(client, db_session):
    _, h = await _finance(client, db_session)
    _, first = await _paid(client, db_session, h)
    first_number, year = first.number, first.fiscal_year
    _, second = await _paid(client, db_session, h)

    assert _number_of(second.number) == _number_of(first_number) + 1
    counter = await db_session.get(DocumentCounter, ("receipt", year))
    await db_session.refresh(counter)
    assert counter.last_number == _number_of(second.number)


async def test_only_the_recipient_and_finance_read_a_document(client, db_session):
    member, member_h = await _user(client, db_session, prefix="doc_own")
    _, other_h = await _user(client, db_session, prefix="doc_other")
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h, member)

    assert (await client.get(f"/document/{receipt.id}", headers=member_h)).status_code == 200
    assert (await client.get(f"/document/{receipt.id}", headers=other_h)).status_code == 404
    assert (await client.get(f"/document/{receipt.id}/pdf", headers=other_h)).status_code == 404
    assert (await client.get("/document/", headers=member_h)).status_code == 403

    found = (
        await client.get(
            "/document/", params={"type": "receipt", "q": receipt.number}, headers=h
        )
    ).json()
    assert [d["id"] for d in found["items"]] == [receipt.id]
    by_name = (
        await client.get("/document/", params={"q": member["name"]}, headers=h)
    ).json()
    assert receipt.id in {d["id"] for d in by_name["items"]}


# --- delivery ---


async def test_the_pdf_is_stored_once_and_mailed(client, db_session, files, mails):
    member, member_h = await _user(client, db_session, prefix="doc_mail")
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h, member)

    await _deliver(db_session)

    doc = await db_session.get(Document, receipt.id)
    path = f"AssoCORE/Documents/receipt/{doc.fiscal_year}/{doc.number}.pdf"
    assert doc.pdf_path == path and files[path].startswith(b"%PDF")
    assert b"Les Amis du Code" in files[path] and doc.number.encode() in files[path]
    (sent,) = [m for m in mails if doc.number in m["subject"]]
    assert sent["to"] == member["mail"]
    (attachment,) = sent["attachments"]
    assert (attachment.filename, attachment.data) == (f"{doc.number}.pdf", files[path])
    assert doc.sent_at is not None
    assert await db_session.scalar(
        select(DocumentDelivery).where(DocumentDelivery.document_id == doc.id)
    ) is None

    pdf = await client.get(f"/document/{doc.id}/pdf", headers=member_h)
    assert pdf.status_code == 200 and pdf.content == files[path]
    assert pdf.headers["content-type"] == "application/pdf"

    # Resending mails the stored copy: it is never rendered again.
    files[path] = b"%PDF the legal copy"
    assert (
        await client.post(f"/document/{doc.id}/resend", headers=member_h)
    ).status_code == 202
    await _deliver(db_session)
    assert mails[-1]["attachments"][0].data == b"%PDF the legal copy"


async def test_a_public_payer_is_written_to_at_their_address(client, db_session, mails):
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h, payer_email="jeanne@example.com")

    await _deliver(db_session)

    assert any(
        m["to"] == "jeanne@example.com" and receipt.number in m["subject"] for m in mails
    )


async def test_without_mail_the_pdf_is_still_stored(client, db_session, files, monkeypatch):
    monkeypatch.setattr(mail, "MAIL_ENABLED", False)
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h)

    await _deliver(db_session)

    doc = await db_session.get(Document, receipt.id)
    assert doc.pdf_path in files and doc.sent_at is None


async def test_a_failing_mail_is_retried_then_reported(client, db_session, mails):
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h, payer_email="x@example.com")
    mails.ok = False

    await rules.deliver_pending(db_session)
    row = await db_session.scalar(
        select(DocumentDelivery).where(DocumentDelivery.document_id == receipt.id)
    )
    assert (row.status, row.attempts) == ("pending", 1)
    # Its PDF is stored already: only the mail is retried.
    doc = await db_session.get(Document, receipt.id)
    assert doc.pdf_path is not None

    for _ in range(4):
        row.run_at = utcnow() - timedelta(seconds=1)
        await db_session.commit()
        await rules.deliver_pending(db_session)
        db_session.expire_all()
        row = await db_session.scalar(
            select(DocumentDelivery).where(DocumentDelivery.document_id == receipt.id)
        )
    assert row is None  # given up
    told = await db_session.scalar(
        select(Notification).where(
            Notification.message.contains(receipt.number)
        )
    )
    assert told is not None


async def test_an_incomplete_identity_holds_the_delivery(client, db_session, files, mails):
    await db_session.execute(delete(Setting))
    await db_session.commit()
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h, payer_email="wait@example.com")
    # Issued and numbered all the same: a payment can't be refused for it.
    assert receipt.number and receipt.snapshot["association"] is None

    await rules.deliver_pending(db_session)
    row = await db_session.scalar(
        select(DocumentDelivery).where(DocumentDelivery.document_id == receipt.id)
    )
    assert row.waiting_since is not None and row.attempts == 0
    assert not any(receipt.number in m["subject"] for m in mails)

    for key, value in IDENTITY.items():
        db_session.add(Setting(key=key, value=value))
    row.run_at = utcnow() - timedelta(seconds=1)
    await db_session.commit()
    await _deliver(db_session)

    doc = await db_session.get(Document, receipt.id)
    assert doc.snapshot["association"]["association_name"] == "Les Amis du Code"
    assert doc.pdf_path in files and doc.sent_at is not None


async def test_admins_hear_of_a_missing_identity_once(client, db_session):
    await db_session.execute(delete(Setting))
    await db_session.execute(
        delete(Notification).where(Notification.message.contains("identité de l'association"))
    )
    await db_session.commit()
    _, h = await _finance(client, db_session)
    for _ in range(3):
        await _paid(client, db_session, h)

    await rules.deliver_pending(db_session)

    told = (
        await db_session.scalars(
            select(Notification.user_id).where(
                Notification.message.contains("identité de l'association")
            )
        )
    ).all()
    # One per admin, not one per waiting document.
    assert told and len(told) == len(set(told))


async def test_a_resend_waits_for_a_delivery_in_progress(client, db_session):
    member, member_h = await _user(client, db_session, prefix="doc_busy")
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h, member)
    row = await db_session.scalar(
        select(DocumentDelivery).where(DocumentDelivery.document_id == receipt.id)
    )
    # As the worker leaves it while it renders and mails.
    row.status, row.locked_until = "processing", utcnow() + timedelta(minutes=5)
    await db_session.commit()

    resp = await client.post(f"/document/{receipt.id}/resend", headers=member_h)
    assert resp.status_code == 409

    # A lease that ran out (a crashed worker) is taken over.
    row.locked_until = utcnow() - timedelta(seconds=1)
    await db_session.commit()
    resp = await client.post(f"/document/{receipt.id}/resend", headers=member_h)
    assert resp.status_code == 202


# --- credit notes ---


async def test_refunds_issue_credit_notes_never_above_the_receipt(client, db_session):
    member, member_h = await _user(client, db_session, prefix="doc_refund")
    _, h = await _finance(client, db_session)
    pid, receipt = await _paid(client, db_session, h, member)

    part = await client.post(f"/payment/{pid}/refund", json={"amount_cents": 500}, headers=h)
    assert part.status_code == 200, part.text
    out = (await client.get(f"/document/{receipt.id}", headers=member_h)).json()
    assert (out["credited_cents"], out["credit_state"]) == (500, "partial")
    (note_link,) = out["credit_notes"]
    note = (await client.get(f"/document/{note_link['id']}", headers=member_h)).json()
    assert note["type"] == "credit_note" and note["number"].startswith("A")
    assert note["total_cents"] == -500
    assert note["recipient_user_id"] == member["id"]
    assert [c["id"] for c in note["corrects"]] == [receipt.id]

    await client.post(f"/payment/{pid}/refund", json={}, headers=h)
    out = (await client.get(f"/document/{receipt.id}", headers=member_h)).json()
    assert (out["credited_cents"], out["credit_state"]) == (2000, "full")
    assert len(out["credit_notes"]) == 2

    # Nothing is left: a further credit is refused.
    db_session.expire_all()
    doc = await db_session.get(Document, receipt.id)
    assert await rules.credit(db_session, [doc], 100, "Trop") is None


async def test_a_dashboard_refund_is_credited_once(client, db_session, stripe):  # noqa: F811
    from tests.test_payments import _checkout, _complete, _webhook

    p = await _checkout(db_session, kind="donation", amount=4000)
    pid = p.id
    await _complete(client, p, intent="pi_doc")
    db_session.expire_all()
    receipt_id = await db_session.scalar(
        select(Document.id).where(Document.payment_id == pid)
    )
    assert receipt_id is not None

    for event_id in ("evt_doc_r1", "evt_doc_r1", "evt_doc_r2"):
        await _webhook(
            client,
            "charge.refunded",
            {"object": "charge", "payment_intent": "pi_doc", "amount_refunded": 1500},
            event_id=event_id,
        )
    db_session.expire_all()
    notes = (
        await db_session.execute(
            select(DocumentReference).where(DocumentReference.document_id == receipt_id)
        )
    ).all()
    assert len(notes) == 1
    assert await rules.credited_cents(db_session, receipt_id) == 1500


# --- the fiscal year ---


async def test_issued_documents_lock_the_start_month(client, db_session):
    from tests.test_roles import _admin, _auth

    _, h = await _finance(client, db_session)
    await _paid(client, db_session, h)
    _, admin = await _admin(client, db_session, "doc_fy_admin")

    resp = await client.put(
        "/settings/", json={"fiscal_year_start_month": 1}, headers=_auth(admin)
    )
    assert resp.status_code == 409


# --- retention and GDPR ---


async def test_documents_are_purged_after_the_retention(client, db_session, files):
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h)
    await _deliver(db_session)
    doc = await db_session.get(Document, receipt.id)
    path = doc.pdf_path
    year = doc.fiscal_year

    assert await rules.purge_documents(db_session, 10, year + 10) == 0
    assert path in files
    await rules.purge_documents(db_session, 10, year + 11)

    db_session.expire_all()
    assert await db_session.get(Document, receipt.id) is None
    assert path not in files
    assert await db_session.get(DocumentCounter, ("receipt", year)) is None


async def test_export_and_erasure(client, db_session):
    member, member_h = await _user(client, db_session, prefix="doc_gdpr")
    _, h = await _finance(client, db_session)
    _, receipt = await _paid(client, db_session, h, member)

    data = (await client.get("/user/me/export", headers=member_h)).json()["documents"]
    assert [d["number"] for d in data] == [receipt.number]
    assert data[0]["lines"][0]["unit_cents"] == 2000

    assert (await client.delete("/user/me", headers=member_h)).status_code == 204
    db_session.expire_all()
    doc = await db_session.get(Document, receipt.id)
    # An accounting record: kept, detached, under the name it was issued to.
    assert doc.recipient_user_id is None
    assert doc.recipient_name == f"{member['firstname']} {member['name']}"


# --- rendering ---


def _sample(doc_type="receipt", **snapshot) -> Document:
    return Document(
        type=doc_type,
        number="R2026-0042",
        fiscal_year=2026,
        status="issued",
        recipient_name="Jeanne <b>Donatrice</b>",
        total_cents=123456,
        issued_at=utcnow(),
        snapshot={
            "recipient": {"name": "Jeanne <b>Donatrice</b>", "address": None, "siret": None},
            "lines": [
                {"label": "Don", "quantity": 1, "unit_cents": 123456, "total_cents": 123456}
            ],
            "association": {
                **{k: None for k in rules.IDENTITY_KEYS},
                **IDENTITY,
                "association_rna": "W751234567",
                "legal_vat_mention": "TVA non applicable, art. 293 B du CGI",
            },
            "payment": {"method": "cheque", "paid_at": date(2026, 10, 3).isoformat()},
            **snapshot,
        },
    )


def test_the_html_prints_the_snapshot_escaped():
    html = rules.render_html(_sample())
    assert "R2026-0042" in html and "Les Amis du Code" in html
    assert "W751234567" in html and "293 B du CGI" in html
    assert "1 234,56 €" in html and "chèque" in html and "03/10/2026" in html
    assert "<b>Donatrice</b>" not in html and "&lt;b&gt;" in html


def test_a_credit_note_names_what_it_corrects():
    doc = _sample(
        "credit_note",
        references=[
            {"type": "receipt", "number": "R2026-0001", "issued_at": None},
            {"type": "tax_receipt", "number": "D2026-0001", "issued_at": None},
        ],
    )
    html = rules.render_html(doc)
    assert "R2026-0001" in html and "D2026-0001" in html
    assert "réduction d'impôt" in html


def test_dates_are_printed_in_the_association_timezone():
    # 00:30 in Paris on 1 January is still 31 December in UTC.
    assert rules._date(datetime(2026, 12, 31, 23, 30)) == "01/01/2027"
    assert rules._date("2026-12-31T23:30:00") == "01/01/2027"
    assert rules._date("2026-10-03") == "03/10/2026"


def test_rendering_reaches_only_its_own_files():
    font = next(p for p in rules.TEMPLATES.rglob("*") if p.suffix in (".ttf", ".woff", ".woff2"))
    assert rules.allowed_url(font.as_uri())
    assert rules.allowed_url("data:image/png;base64,AAAA")
    assert not rules.allowed_url("file:///etc/passwd")
    assert not rules.allowed_url(f"file://{rules.TEMPLATES}/../../core/documents.py")
    assert not rules.allowed_url("https://example.org/pixel.png")


def _weasyprint_works() -> bool:
    if importlib.util.find_spec("weasyprint") is None:
        return False
    try:
        import weasyprint  # noqa: F401
    except OSError:  # its native libraries (pango) are missing
        return False
    return True


@pytest.mark.skipif(not _weasyprint_works(), reason="WeasyPrint's libraries are missing")
def test_weasyprint_renders_a_real_pdf(caplog):
    pdf = REAL_HTML_TO_PDF(rules.render_html(_sample()))
    assert pdf.startswith(b"%PDF-") and len(pdf) > 1000
    # Its own font loaded through the restricted fetcher: nothing failed to load.
    assert not [
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("weasyprint") and "load" in r.getMessage().lower()
    ]
