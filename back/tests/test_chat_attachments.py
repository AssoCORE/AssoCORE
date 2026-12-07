"""F6 (#238): attachments with the XSS rules and sweepers, presence, and one
offline notification per conversation."""

import io
import posixpath
from datetime import timedelta

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.core import app_files
from app.core import messaging as chat
from app.core.realtime import mark_present, online
from app.core.worker import utcnow
from app.db.models import (
    ConversationNotification,
    MessageAttachment,
    MessageFanout,
    Notification,
)
from tests.test_messaging import _dm, _send, _user


def _image(fmt: str, **save) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(out, fmt, **save)
    return out.getvalue()


PNG = _image("PNG")
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


@pytest.fixture(autouse=True)
def files(monkeypatch):
    """The admin Nextcloud as a dict: path → bytes."""
    store: dict[str, bytes] = {}

    async def put(path, data):
        store[path] = data

    async def get(path):
        return store[path]

    async def remove(path):
        for p in [p for p in store if p == path or p.startswith(path + "/")]:
            del store[p]

    async def folders(folder):
        return sorted(
            {posixpath.dirname(p) for p in store if p.startswith(folder + "/")}
        )

    async def orphans(folder, known, older_than):
        return [p for p in store if posixpath.dirname(p) == folder and p not in known]

    for name, fn in (
        ("put", put),
        ("get", get),
        ("remove", remove),
        ("folders", folders),
        ("orphans", orphans),
    ):
        monkeypatch.setattr(app_files, name, fn)
    return store


async def _upload(
    client, headers, conv_id, data=PNG, name="photo.png", ctype="image/png"
):
    return await client.post(
        f"/conversation/{conv_id}/attachments",
        files={"file": (name, data, ctype)},
        headers=headers,
    )


async def _pair(client, db_session):
    alice, alice_h = await _user(client, db_session)
    bob, bob_h = await _user(client, db_session)
    dm = await _dm(client, alice_h, bob["id"])
    return alice, alice_h, bob, bob_h, dm


# --- attachments ---


async def test_images_show_inline_and_the_rest_downloads(client, db_session, files):
    _, alice_h, _, bob_h, dm = await _pair(client, db_session)
    png = (await _upload(client, alice_h, dm["id"])).json()
    # The client's type is ignored: these bytes are SVG, so they download.
    svg = (await _upload(client, alice_h, dm["id"], SVG, "cat.png", "image/png")).json()
    # Re-encoded to WebP, as in the feed.
    assert (png["content_type"], png["inline"], png["filename"]) == (
        "image/webp",
        True,
        "photo.webp",
    )
    assert (svg["content_type"], svg["inline"]) == ("application/octet-stream", False)

    # Not sent yet: only the uploader can fetch it.
    assert (
        await client.get(f"/attachment/{png['id']}", headers=bob_h)
    ).status_code == 404
    resp = await client.post(
        f"/conversation/{dm['id']}/messages",
        json={"attachment_ids": [png["id"], svg["id"]]},
        headers=alice_h,
    )
    assert resp.status_code == 201 and resp.json()["body"] is None
    assert [a["id"] for a in resp.json()["attachments"]] == [png["id"], svg["id"]]

    shown = await client.get(f"/attachment/{png['id']}", headers=bob_h)
    assert shown.status_code == 200 and shown.content[8:12] == b"WEBP"
    assert shown.headers["content-type"] == "image/webp"
    assert shown.headers["content-disposition"].startswith("inline")
    assert shown.headers["x-content-type-options"] == "nosniff"
    saved = await client.get(f"/attachment/{svg['id']}", headers=bob_h)
    assert saved.headers["content-type"] == "application/octet-stream"
    assert saved.headers["content-disposition"].startswith("attachment")
    assert "sandbox" in saved.headers["content-security-policy"]


async def test_photos_lose_their_metadata(client, db_session, files):
    _, alice_h, _, _, dm = await _pair(client, db_session)
    exif = Image.Exif()
    exif[0x010F] = "SpyCam"  # Make
    exif[0x8825] = {2: (48.0, 51.0, 24.0)}  # GPSInfo: latitude
    photo = _image("JPEG", exif=exif.tobytes())
    assert b"SpyCam" in photo

    a = (
        await _upload(client, alice_h, dm["id"], photo, "beach.jpg", "image/jpeg")
    ).json()
    assert a["content_type"] == "image/webp" and a["filename"] == "beach.webp"
    stored = next(iter(files.values()))
    assert b"SpyCam" not in stored and not Image.open(io.BytesIO(stored)).getexif()


async def test_photos_are_reencoded_off_the_event_loop(
    client, db_session, files, monkeypatch
):
    import threading

    from app.routes import conversations

    threads = []
    real = conversations.reencode

    def spy(*args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(conversations, "reencode", spy)
    _, alice_h, _, _, dm = await _pair(client, db_session)

    assert (await _upload(client, alice_h, dm["id"])).status_code == 201
    assert threads == [False]


async def test_attachments_are_checked_on_the_way_in(client, db_session, monkeypatch):
    alice, alice_h, bob, bob_h, dm = await _pair(client, db_session)
    _, eve_h = await _user(client, db_session)
    assert (await _upload(client, eve_h, dm["id"])).status_code == 404

    mine = (await _upload(client, alice_h, dm["id"])).json()
    stolen = await client.post(
        f"/conversation/{dm['id']}/messages",
        json={"attachment_ids": [mine["id"]]},
        headers=bob_h,
    )
    assert stolen.status_code == 422
    assert (
        await client.post(
            f"/conversation/{dm['id']}/messages", json={}, headers=alice_h
        )
    ).status_code == 422
    too_many = await client.post(
        f"/conversation/{dm['id']}/messages",
        json={"attachment_ids": list(range(1, 12))},
        headers=alice_h,
    )
    assert too_many.status_code == 422

    monkeypatch.setattr(chat, "ATTACHMENT_MAX_BYTES", 10)
    assert (await _upload(client, alice_h, dm["id"])).status_code == 413


async def test_a_deleted_messages_files_are_hidden_then_purged(
    client, db_session, files
):
    _, alice_h, _, bob_h, dm = await _pair(client, db_session)
    a = (await _upload(client, alice_h, dm["id"])).json()
    msg = (
        await client.post(
            f"/conversation/{dm['id']}/messages",
            json={"body": "look", "attachment_ids": [a["id"]]},
            headers=alice_h,
        )
    ).json()
    await client.delete(f"/message/{msg['id']}", headers=alice_h)

    item = (
        await client.get(f"/conversation/{dm['id']}/messages", headers=bob_h)
    ).json()["items"][0]
    assert item["attachments"] == []
    assert (
        await client.get(f"/attachment/{a['id']}", headers=bob_h)
    ).status_code == 404
    assert (
        await client.get(f"/attachment/{a['id']}", headers=alice_h)
    ).status_code == 404

    await chat.purge_deleted_messages(db_session, 30, now=utcnow() + timedelta(days=31))
    assert await db_session.get(MessageAttachment, a["id"]) is None
    assert files == {}


async def test_unsent_uploads_expire_and_stray_files_are_reconciled(
    client, db_session, files
):
    _, alice_h, _, _, dm = await _pair(client, db_session)
    draft = (await _upload(client, alice_h, dm["id"])).json()
    files["AssoCORE/Conversations/999999/stray"] = (
        b"x"  # a deleted conversation's folder
    )
    files[f"AssoCORE/Conversations/{dm['id']}/lost"] = (
        b"x"  # a file whose row never committed
    )

    assert (
        await chat.sweep_draft_attachments(
            db_session, now=utcnow() + timedelta(hours=23)
        )
        == 0
    )
    assert (
        await chat.sweep_draft_attachments(
            db_session, now=utcnow() + timedelta(hours=25)
        )
        >= 1
    )
    assert await db_session.get(MessageAttachment, draft["id"]) is None
    await chat.reconcile_files(db_session)
    assert files == {}


async def test_leaving_an_empty_group_removes_its_files(client, db_session, files):
    _, owner_h = await _user(client, db_session)
    group = (
        await client.post(
            "/conversation/group", json={"title": "Solo"}, headers=owner_h
        )
    ).json()
    a = (await _upload(client, owner_h, group["id"])).json()
    await client.post(
        f"/conversation/{group['id']}/messages",
        json={"attachment_ids": [a["id"]]},
        headers=owner_h,
    )
    await client.post(f"/conversation/{group['id']}/leave", headers=owner_h)
    assert files == {}


async def test_the_export_lists_my_files_and_erasure_drops_them(
    client, db_session, files
):
    leaving, leaving_h, _, friend_h, dm = await _pair(client, db_session)
    a = (
        await _upload(
            client, leaving_h, dm["id"], name="plan.pdf", data=b"%PDF-1.7 ..."
        )
    ).json()
    await client.post(
        f"/conversation/{dm['id']}/messages",
        json={"attachment_ids": [a["id"]]},
        headers=leaving_h,
    )
    draft = (await _upload(client, leaving_h, dm["id"])).json()

    data = (await client.get("/user/me/export", headers=leaving_h)).json()["messaging"]
    assert data["messages"][0]["attachments"][0]["filename"] == "plan.pdf"
    assert data["messages"][0]["attachments"][0]["content_type"] == "application/pdf"

    assert (await client.delete("/user/me", headers=leaving_h)).status_code == 204
    for attachment in (a, draft):
        assert await db_session.get(MessageAttachment, attachment["id"]) is None
    assert (
        await client.get(f"/attachment/{a['id']}", headers=friend_h)
    ).status_code == 404
    await chat.reconcile_files(db_session)
    assert files == {}


# --- presence and offline notifications ---


async def test_presence_follows_the_stream_key():
    await mark_present(7)
    assert await online([7, 8]) == {7}


async def test_offline_members_get_one_notification_per_conversation(
    client, db_session
):
    alice, alice_h, bob, bob_h, dm = await _pair(client, db_session)
    for text in ("one", "two"):
        last = await _send(client, alice_h, dm["id"], text)

    mine = (
        (
            await db_session.execute(
                select(Notification).where(Notification.user_id == bob["id"])
            )
        )
        .scalars()
        .all()
    )
    assert (
        len(mine) == 1
        and mine[0].message == f"2 new messages from {alice['firstname']}"
    )
    assert mine[0].read is False
    assert (await client.get("/user/notification/", headers=bob_h)).json()["items"][0][
        "link"
    ] == (f"/messages?conversation={dm['id']}")

    await client.post(
        f"/conversation/{dm['id']}/read", json={"message_id": last["id"]}, headers=bob_h
    )
    await db_session.refresh(mine[0])
    assert mine[0].read is True
    # Alice, the sender, was never notified.
    assert not await db_session.scalar(
        select(func.count()).where(Notification.user_id == alice["id"])
    )


async def test_connected_members_are_not_notified(client, db_session):
    _, alice_h, bob, _, dm = await _pair(client, db_session)
    await mark_present(bob["id"])
    await _send(client, alice_h, dm["id"])
    assert not await db_session.scalar(
        select(func.count()).where(Notification.user_id == bob["id"])
    )


async def test_large_conversations_notify_through_the_worker(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(chat, "FANOUT_INLINE_MAX", 1)
    _, alice_h, bob, _, dm = await _pair(client, db_session)
    await _send(client, alice_h, dm["id"])
    assert await db_session.scalar(select(func.count()).select_from(MessageFanout)) == 1
    assert not await db_session.scalar(
        select(func.count()).where(Notification.user_id == bob["id"])
    )

    assert await chat.run_fanouts(db_session) == 1
    assert (
        await db_session.scalar(
            select(func.count()).where(Notification.user_id == bob["id"])
        )
        == 1
    )
    assert await db_session.scalar(select(func.count()).select_from(MessageFanout)) == 0


async def test_erasure_forgets_the_notification_record(client, db_session):
    _, alice_h, bob, bob_h, dm = await _pair(client, db_session)
    await _send(client, alice_h, dm["id"])
    assert (
        await db_session.get(ConversationNotification, (dm["id"], bob["id"]))
        is not None
    )
    await client.delete("/user/me", headers=bob_h)
    db_session.expire_all()
    assert await db_session.get(ConversationNotification, (dm["id"], bob["id"])) is None
