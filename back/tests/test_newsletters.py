"""Writing and sending newsletters (F5, part 2)."""

import io
import itertools
from datetime import date, timedelta
from email import message_from_bytes, policy

import pytest
from PIL import Image
from sqlalchemy import delete, select, update

from app.core import app_files, mail
from app.core import newsletters as nl
from app.core.worker import utcnow
from app.db.models import (
    Membership,
    Newsletter,
    NewsletterDelivery,
    NewsletterImage,
    NewsletterSubscriber,
    Post,
    event_registrations,
)
from tests.test_roles import _auth, _grant, _register_and_login

_n = itertools.count()
TODAY = date.today()


@pytest.fixture(autouse=True)
async def _clean(db_session):
    """Newsletters from other tests would take the worker's turn."""
    await db_session.execute(delete(NewsletterDelivery))
    await db_session.execute(delete(NewsletterImage))
    await db_session.execute(delete(Newsletter))
    # Their feed entries too: SQLite reuses the IDs.
    await db_session.execute(delete(Post).where(Post.kind == "newsletter"))
    await db_session.commit()


@pytest.fixture(autouse=True)
def files(monkeypatch):
    store: dict[str, bytes] = {}

    async def put(path, data):
        store[path] = data

    async def get(path):
        return store[path]

    async def remove(path):
        store.pop(path, None)

    for name, fn in (("put", put), ("get", get), ("remove", remove)):
        monkeypatch.setattr(app_files, name, fn)
    return store


@pytest.fixture
def outbox(monkeypatch):
    """Messages handed to SMTP. Addresses in `outbox.failing` fail."""

    class Box(list):
        failing: set[str] = set()
        down = False

    box = Box()
    box.failing = set()

    async def fake(messages, *, purpose):
        if box.down:
            return [mail.NOT_TRIED + "SMTPConnectError"] * len(messages)
        results = []
        for m in messages:
            if m["To"] in box.failing:
                results.append("SMTPRecipientsRefused")
            else:
                box.append(m)
                results.append(None)
        return results

    monkeypatch.setattr(mail, "send_batch", fake)
    return box


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (20, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


async def _person(client, db_session, *roles, prefix="nl", opt_in=False, member=False):
    user, tokens = await _register_and_login(client, f"{prefix}{next(_n)}")
    for role in roles:
        await _grant(db_session, user["id"], role)
    if opt_in:
        resp = await client.put(
            "/newsletter/subscription", json={"subscribed": True}, headers=_auth(tokens)
        )
        assert resp.status_code == 200, resp.text
    if member:
        db_session.add(
            Membership(
                user_id=user["id"],
                valid_from=TODAY - timedelta(days=10),
                valid_until=TODAY + timedelta(days=300),
            )
        )
        await db_session.commit()
    return user, tokens


async def _draft(client, tokens, **body) -> dict:
    payload = {
        "subject": "Des nouvelles",
        "body_md": "# Bonjour\n\nVoici **la** lettre.",
        "audience": {"members": True},
        **body,
    }
    resp = await client.post("/newsletter/", json=payload, headers=_auth(tokens))
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _drain(db_session, now=None) -> None:
    """Run the worker's newsletter poller until the newsletter is done, one
    minute apart."""
    now = now or utcnow()
    for _ in range(20):
        await nl.start_due(db_session, now)
        await nl.send_batch(db_session, now)
        now += timedelta(minutes=1, seconds=1)
    db_session.expire_all()


# --- rendering ---


def test_markdown_is_sanitised():
    html = nl.body_html(
        "<script>alert(1)</script>\n\n"
        "[ok](https://example.org) [bad](javascript:alert(1))\n\n"
        "![remote](https://tracker.example/pixel.png) ![ours](asset:7) ![gone](asset:8)",
        {7: "cid:abc"},
    )
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert 'href="https://example.org"' in html
    assert "href=\"javascript" not in html
    assert "tracker.example" not in html
    assert 'src="cid:abc"' in html
    assert "gone" not in html
    assert 'style="' in html


def test_text_part_names_images():
    assert nl.body_text("Voir ![la salle](asset:3) et ![](asset:4)") == (
        "Voir [Image : la salle] et [Image]"
    )


# --- writing ---


async def test_writers_draft_and_members_cannot(client, db_session):
    _, writer = await _person(client, db_session, "staff")
    _, member = await _person(client, db_session)

    draft = await _draft(client, writer)
    assert draft["status"] == "draft" and draft["images"] == []

    assert (await client.get("/newsletter/", headers=_auth(member))).status_code == 403
    listed = (await client.get("/newsletter/?status=draft", headers=_auth(writer))).json()
    assert [n["id"] for n in listed["items"]] == [draft["id"]]
    # The other newsletter routers still answer.
    assert (await client.get("/newsletter/subscription", headers=_auth(member))).status_code == 200


async def test_images_preview_and_delete(client, db_session, files):
    _, writer = await _person(client, db_session, "communication")
    draft = await _draft(client, writer)

    resp = await client.post(
        f"/newsletter/{draft['id']}/images",
        files={"file": ("photo.png", _png(), "image/png")},
        headers=_auth(writer),
    )
    assert resp.status_code == 201, resp.text
    image = resp.json()
    assert image["content_type"] in ("image/png", "image/jpeg")
    assert image["markdown"] == f"![](asset:{image['id']})"

    await client.put(
        f"/newsletter/{draft['id']}",
        json={"body_md": f"Regardez ![la salle]({'asset:' + str(image['id'])})"},
        headers=_auth(writer),
    )
    preview = (
        await client.post(f"/newsletter/{draft['id']}/preview", headers=_auth(writer))
    ).json()
    assert f"data:{image['content_type']};base64," in preview["html"]
    assert "Se désinscrire" not in preview["html"]

    served = await client.get(f"/newsletter/image/{image['id']}", headers=_auth(writer))
    assert served.status_code == 200 and served.headers["x-content-type-options"] == "nosniff"

    bad = await client.post(
        f"/newsletter/{draft['id']}/images",
        files={"file": ("x.png", b"not an image", "image/png")},
        headers=_auth(writer),
    )
    assert bad.status_code == 422

    assert len(files) == 1
    resp = await client.delete(f"/newsletter/{draft['id']}", headers=_auth(writer))
    assert resp.status_code == 204
    assert files == {}


async def test_send_test_goes_to_the_writer(client, db_session, outbox):
    user, writer = await _person(client, db_session, "staff")
    draft = await _draft(client, writer)

    resp = await client.post(f"/newsletter/{draft['id']}/test", headers=_auth(writer))

    assert resp.json() == {"sent": True}
    [msg] = outbox
    assert msg["To"] == user["mail"] and msg["Subject"] == "[Test] Des nouvelles"
    db_session.expire_all()
    assert (await db_session.get(Newsletter, draft["id"])).status == "draft"


# --- sending ---


async def test_only_senders_send(client, db_session):
    _, staff = await _person(client, db_session, "staff")
    draft = await _draft(client, staff)

    for action in ("send", "schedule"):
        resp = await client.post(
            f"/newsletter/{draft['id']}/{action}",
            json={"at": (utcnow() + timedelta(hours=1)).isoformat()},
            headers=_auth(staff),
        )
        assert resp.status_code == 403


async def test_send_reaches_the_right_people(client, db_session, outbox):
    _, sender = await _person(client, db_session, "communication")
    member, member_t = await _person(client, db_session, opt_in=True, member=True)
    lapsed, _ = await _person(client, db_session, opt_in=True)
    silent, _ = await _person(client, db_session, member=True)
    registrant, _ = await _person(client, db_session, opt_in=True)
    event_id = 900_000 + next(_n)
    await db_session.execute(
        event_registrations.insert().values(
            [
                {"event_id": event_id, "user_id": registrant["id"]},
                {"event_id": event_id, "user_id": member["id"]},  # once only
            ]
        )
    )
    external = NewsletterSubscriber(email=f"ext{next(_n)}@example.org", status="active")
    pending = NewsletterSubscriber(email=f"pend{next(_n)}@example.org", status="pending")
    db_session.add_all([external, pending])
    await db_session.commit()
    external_id, external_email, pending_email = external.id, external.email, pending.email
    draft = await _draft(
        client,
        sender,
        audience={"members": True, "event_ids": [event_id], "external": True},
    )

    resp = await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "sending"
    await _drain(db_session)

    to = [m["To"] for m in outbox]
    assert to.count(member["mail"]) == 1
    assert registrant["mail"] in to and external_email in to
    assert lapsed["mail"] not in to and silent["mail"] not in to and pending_email not in to

    n = await db_session.get(Newsletter, draft["id"])
    assert (n.status, n.sent_count, n.failed_count) == ("sent", len(outbox), 0)
    assert n.recipients_count == len(outbox)

    msg = next(m for m in outbox if m["To"] == external_email)
    assert "List-Unsubscribe=One-Click" in msg["List-Unsubscribe-Post"]
    assert f"token=s.{external_id}." in msg["List-Unsubscribe"]
    parsed = message_from_bytes(msg.as_bytes(), policy=policy.default)
    assert "Se désinscrire" in parsed.get_body(("html",)).get_content()
    assert "Se désinscrire" in parsed.get_body(("plain",)).get_content()

    # Members read it in the app, from the feed.
    post = await db_session.scalar(select(Post).where(Post.newsletter_id == draft["id"]))
    assert post is not None and post.kind == "newsletter"
    web = await client.get(f"/newsletter/{draft['id']}/web", headers=_auth(member_t))
    assert web.status_code == 200 and "Bonjour" in web.json()["html"]


async def test_images_travel_inline(client, db_session, outbox):
    _, sender = await _person(client, db_session, "communication")
    user, _ = await _person(client, db_session, opt_in=True, member=True)
    draft = await _draft(client, sender)
    image = (
        await client.post(
            f"/newsletter/{draft['id']}/images",
            files={"file": ("p.png", _png(), "image/png")},
            headers=_auth(sender),
        )
    ).json()
    await client.put(
        f"/newsletter/{draft['id']}",
        json={"body_md": f"![salle](asset:{image['id']})"},
        headers=_auth(sender),
    )

    await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))
    await _drain(db_session)

    msg = next(m for m in outbox if m["To"] == user["mail"])
    parsed = message_from_bytes(msg.as_bytes(), policy=policy.default)
    html = parsed.get_body(("html",)).get_content()
    [inline] = [p for p in parsed.walk() if p.get_content_maintype() == "image"]
    assert f'src="cid:{inline["Content-ID"][1:-1]}"' in html
    assert "[Image : salle]" in parsed.get_body(("plain",)).get_content()


async def test_too_big_is_refused(client, db_session, monkeypatch):
    _, sender = await _person(client, db_session, "admin")
    draft = await _draft(client, sender)
    monkeypatch.setattr(nl, "NEWSLETTER_MAX_EMAIL_BYTES", 100)

    resp = await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))

    assert resp.status_code == 422 and "limit" in resp.json()["detail"]


async def test_batches_are_rate_limited_and_retried(client, db_session, outbox, monkeypatch):
    monkeypatch.setattr(nl, "NEWSLETTER_RATE_PER_MIN", 2)
    _, sender = await _person(client, db_session, "communication")
    people = [await _person(client, db_session, opt_in=True, member=True) for _ in range(3)]
    broken = people[0][0]["mail"]
    outbox.failing.add(broken)
    draft = await _draft(client, sender)
    await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))

    now = utcnow()
    first = await nl.send_batch(db_session, now)
    # The same minute: nothing more.
    assert first == 2 and await nl.send_batch(db_session, now + timedelta(seconds=30)) == 0
    await _drain(db_session, now + timedelta(minutes=1, seconds=1))

    rows = (
        await db_session.execute(
            select(NewsletterDelivery.email, NewsletterDelivery.status, NewsletterDelivery.attempts)
            .where(NewsletterDelivery.newsletter_id == draft["id"])
        )
    ).all()
    failed = [(s, a) for e, s, a in rows if e == broken]
    assert failed == [("failed", nl.MAX_ATTEMPTS)]
    n = await db_session.get(Newsletter, draft["id"])
    assert n.status == "sent" and n.failed_count == 1 and n.sent_count == len(rows) - 1


async def test_schedule_cancel_and_edit(client, db_session, outbox):
    _, sender = await _person(client, db_session, "communication")
    await _person(client, db_session, opt_in=True, member=True)
    draft = await _draft(client, sender)
    at = utcnow() + timedelta(hours=2)

    past = await client.post(
        f"/newsletter/{draft['id']}/schedule",
        json={"at": (utcnow() - timedelta(hours=1)).isoformat()},
        headers=_auth(sender),
    )
    assert past.status_code == 422
    resp = await client.post(
        f"/newsletter/{draft['id']}/schedule", json={"at": at.isoformat()}, headers=_auth(sender)
    )
    assert resp.json()["status"] == "scheduled"

    # Editing returns it to draft; cancel needs it scheduled.
    edited = await client.put(
        f"/newsletter/{draft['id']}", json={"subject": "Autre"}, headers=_auth(sender)
    )
    assert edited.json()["status"] == "draft" and edited.json()["scheduled_at"] is None
    assert (
        await client.post(f"/newsletter/{draft['id']}/cancel", headers=_auth(sender))
    ).status_code == 409

    await client.post(
        f"/newsletter/{draft['id']}/schedule", json={"at": at.isoformat()}, headers=_auth(sender)
    )
    await nl.start_due(db_session, utcnow())
    db_session.expire_all()
    assert (await db_session.get(Newsletter, draft["id"])).status == "scheduled"

    await _drain(db_session, at + timedelta(seconds=1))
    n = await db_session.get(Newsletter, draft["id"])
    assert n.status == "sent" and outbox
    # Sent: frozen.
    resp = await client.put(f"/newsletter/{draft['id']}", json={"subject": "x"}, headers=_auth(sender))
    assert resp.status_code == 409
    assert (await client.delete(f"/newsletter/{draft['id']}", headers=_auth(sender))).status_code == 409


async def test_empty_audience_is_refused(client, db_session):
    _, sender = await _person(client, db_session, "communication")
    draft = await _draft(client, sender, audience={})

    resp = await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))

    assert resp.status_code == 422


async def test_web_view_is_for_members_newsletters(client, db_session, outbox):
    _, sender = await _person(client, db_session, "communication")
    _, member = await _person(client, db_session)
    draft = await _draft(client, sender, audience={"external": True})

    assert (await client.get(f"/newsletter/{draft['id']}/web", headers=_auth(member))).status_code == 404
    await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))
    await _drain(db_session)

    assert (await client.get(f"/newsletter/{draft['id']}/web", headers=_auth(member))).status_code == 404
    assert (await client.get(f"/newsletter/{draft['id']}/web", headers=_auth(sender))).status_code == 200


# --- GDPR ---


async def test_deliveries_are_exported_erased_and_purged(client, db_session, outbox):
    _, sender = await _person(client, db_session, "communication")
    user, tokens = await _person(client, db_session, opt_in=True, member=True)
    draft = await _draft(client, sender)
    await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))
    await _drain(db_session)

    export = (await client.get("/user/me/export", headers=_auth(tokens))).json()
    assert [r["subject"] for r in export["newsletters_received"]] == ["Des nouvelles"]

    resp = await client.delete("/user/me", headers=_auth(tokens))
    assert resp.status_code in (200, 204)
    left = await db_session.scalar(
        select(NewsletterDelivery.id).where(NewsletterDelivery.email == user["mail"])
    )
    assert left is None

    # The sender goes: the newsletter stays, without them.
    resp = await client.delete("/user/me", headers=_auth(sender))
    assert resp.status_code in (200, 204)
    db_session.expire_all()
    n = await db_session.get(Newsletter, draft["id"])
    assert (n.author_id, n.sent_by, n.status) == (None, None, "sent")

    kept = n.sent_count
    assert await nl.purge_deliveries(db_session, 12, utcnow() + timedelta(days=200)) == 0
    assert await nl.purge_deliveries(db_session, 12, utcnow() + timedelta(days=400)) >= 1
    rows = await db_session.scalar(
        select(NewsletterDelivery.id).where(NewsletterDelivery.newsletter_id == draft["id"])
    )
    assert rows is None
    db_session.expire_all()
    assert (await db_session.get(Newsletter, draft["id"])).sent_count == kept


async def test_unsubscribed_subscriber_takes_their_deliveries(client, db_session, outbox):
    from app.core.newsletter import unsubscribe, unsubscribe_token

    _, sender = await _person(client, db_session, "communication")
    sub = NewsletterSubscriber(email=f"gone{next(_n)}@example.org", status="active")
    db_session.add(sub)
    await db_session.commit()
    sub_id = sub.id
    draft = await _draft(client, sender, audience={"external": True})
    await client.post(f"/newsletter/{draft['id']}/send", headers=_auth(sender))
    await _drain(db_session)

    assert await unsubscribe(db_session, unsubscribe_token(subscriber_id=sub_id), "link")

    left = await db_session.scalar(
        select(NewsletterDelivery.id).where(NewsletterDelivery.subscriber_id == sub_id)
    )
    assert left is None


# --- sending safely ---


async def _sending(client, db_session, n_people=2, **draft):
    _, sender = await _person(client, db_session, "communication")
    people = [await _person(client, db_session, opt_in=True, member=True) for _ in range(n_people)]
    d = await _draft(client, sender, **draft)
    resp = await client.post(f"/newsletter/{d['id']}/send", headers=_auth(sender))
    assert resp.status_code == 200, resp.text
    return d["id"], people


async def _rows(db_session, newsletter_id):
    db_session.expire_all()
    return (
        await db_session.execute(
            select(
                NewsletterDelivery.email,
                NewsletterDelivery.status,
                NewsletterDelivery.attempts,
                NewsletterDelivery.locked_until,
            ).where(NewsletterDelivery.newsletter_id == newsletter_id)
        )
    ).all()


async def test_rows_claimed_by_another_worker_are_skipped(client, db_session, outbox):
    nid, _ = await _sending(client, db_session)
    now = utcnow()
    # Another replica claimed every row and is still sending.
    await db_session.execute(
        update(NewsletterDelivery)
        .where(NewsletterDelivery.newsletter_id == nid)
        .values(locked_until=now + timedelta(minutes=5), attempts=1)
    )
    await db_session.commit()

    assert await nl.send_batch(db_session, now) == 0
    assert outbox == []
    db_session.expire_all()
    assert (await db_session.get(Newsletter, nid)).status == "sending"  # not finished

    # Its lease ran out (a crash): the rows are sent again, once.
    later = now + timedelta(minutes=20)
    await _drain(db_session, later)
    rows = await _rows(db_session, nid)
    assert {r.status for r in rows} == {"sent"} and len(outbox) == len(rows)
    assert all(r.locked_until is None for r in rows)


async def test_the_rate_is_shared_by_every_newsletter(client, db_session, outbox, monkeypatch):
    monkeypatch.setattr(nl, "NEWSLETTER_RATE_PER_MIN", 2)
    first, _ = await _sending(client, db_session)
    second, _ = await _sending(client, db_session)
    now = utcnow()

    assert await nl.send_batch(db_session, now) == 2
    # The same minute: nothing more, whichever newsletter.
    assert await nl.send_batch(db_session, now + timedelta(seconds=30)) == 0
    del first, second


async def test_an_unreachable_relay_costs_no_attempt(client, db_session, outbox):
    nid, _ = await _sending(client, db_session)
    outbox.down = True
    now = utcnow()

    await nl.send_batch(db_session, now)

    rows = await _rows(db_session, nid)
    assert {(r.status, r.attempts, r.locked_until) for r in rows} == {("pending", 0, None)}
    n = await db_session.get(Newsletter, nid)
    assert n.next_batch_at is not None and n.next_batch_at > now
    # It waits, then goes out once the relay is back.
    assert await nl.send_batch(db_session, now + timedelta(minutes=2)) == 0
    outbox.down = False
    await _drain(db_session, now + nl.OUTAGE_BACKOFF + timedelta(minutes=1))
    assert {r.status for r in await _rows(db_session, nid)} == {"sent"}


async def test_opting_out_while_it_goes_out_stops_it(client, db_session, outbox):
    nid, people = await _sending(client, db_session)
    (user, tokens) = people[0]

    resp = await client.put(
        "/newsletter/subscription", json={"subscribed": False}, headers=_auth(tokens)
    )
    assert resp.status_code == 200
    await _drain(db_session)

    assert user["mail"] not in [m["To"] for m in outbox]
    assert user["mail"] not in [r.email for r in await _rows(db_session, nid)]


async def test_a_newsletter_nobody_received_is_not_announced(client, db_session, monkeypatch):
    async def nobody(session, audience):
        return []

    monkeypatch.setattr(nl, "resolve_recipients", nobody)
    nid, _ = await _sending(client, db_session, n_people=0)

    db_session.expire_all()
    n = await db_session.get(Newsletter, nid)
    assert (n.status, n.recipients_count, n.sent_count) == ("sent", 0, 0)
    assert await db_session.scalar(select(Post.id).where(Post.newsletter_id == nid)) is None


async def test_a_subject_on_two_lines_is_refused(client, db_session):
    _, writer = await _person(client, db_session, "staff")
    resp = await client.post(
        "/newsletter/",
        json={"subject": "Bonjour\r\nBcc: x@example.org", "audience": {"members": True}},
        headers=_auth(writer),
    )
    assert resp.status_code == 422
    draft = await _draft(client, writer)
    resp = await client.put(
        f"/newsletter/{draft['id']}", json={"subject": "a\nb"}, headers=_auth(writer)
    )
    assert resp.status_code == 422
