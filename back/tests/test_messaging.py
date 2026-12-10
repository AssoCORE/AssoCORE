"""F6 (#237): conversations, membership and syncing, messages with revisions and
deletion, cursor history, real time, retention, export and erasure."""

import itertools
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core import messaging as chat
from app.core.worker import utcnow
from app.db.models import Conversation, ConversationMember, Message, MessageRevision
from tests.test_roles import _auth, _grant, _register_and_login

_n = itertools.count()


async def _user(client, db_session, *roles):
    user, tokens = await _register_and_login(client, f"chat{next(_n)}")
    for role in roles:
        await _grant(db_session, user["id"], role)
    return user, _auth(tokens)


async def _dm(client, headers, other_id) -> dict:
    resp = await client.post(
        "/conversation/direct", json={"user_id": other_id}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _send(client, headers, conv_id, body="Hello") -> dict:
    resp = await client.post(
        f"/conversation/{conv_id}/messages", json={"body": body}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _conv(client, headers, conv_id):
    return await client.get(f"/conversation/{conv_id}", headers=headers)


async def _event(client, headers) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=5)
    resp = await client.post(
        "/event/",
        json={
            "title": f"Gala {next(_n)}",
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(hours=3)).isoformat(),
            "registrations_limits": 20,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _event_chat_id(db_session, event_id) -> int:
    return (
        await db_session.execute(
            select(Conversation.id).where(Conversation.event_id == event_id)
        )
    ).scalar_one()


# --- direct messages ---


async def test_one_dm_per_pair_with_unread_counts_and_a_read_cursor(client, db_session):
    alice, alice_h = await _user(client, db_session)
    bob, bob_h = await _user(client, db_session)

    conv = await _dm(client, alice_h, bob["id"])
    assert (await _dm(client, bob_h, alice["id"]))["id"] == conv["id"]
    assert conv["other_member"]["id"] == bob["id"] and conv["can_post"] is True
    assert (
        await client.post(
            "/conversation/direct", json={"user_id": alice["id"]}, headers=alice_h
        )
    ).status_code == 422

    first = await _send(client, alice_h, conv["id"], "Hi Bob")
    await _send(client, alice_h, conv["id"], "Are you there?")
    seen = (await _conv(client, bob_h, conv["id"])).json()
    assert (
        seen["unread_count"] == 2 and seen["last_message"]["body"] == "Are you there?"
    )
    assert (await _conv(client, alice_h, conv["id"])).json()["unread_count"] == 0

    await client.post(
        f"/conversation/{conv['id']}/read",
        json={"message_id": first["id"]},
        headers=bob_h,
    )
    assert (await _conv(client, bob_h, conv["id"])).json()["unread_count"] == 1
    listed = (await client.get("/conversation/?kind=direct", headers=bob_h)).json()[
        "items"
    ]
    assert listed[0]["id"] == conv["id"]


async def test_outsiders_get_404(client, db_session):
    _, alice_h = await _user(client, db_session)
    bob, _ = await _user(client, db_session)
    _, eve_h = await _user(client, db_session)
    conv = await _dm(client, alice_h, bob["id"])
    message = await _send(client, alice_h, conv["id"])

    assert (await _conv(client, eve_h, conv["id"])).status_code == 404
    assert (
        await client.get(f"/conversation/{conv['id']}/messages", headers=eve_h)
    ).status_code == 404
    assert (
        await client.post(
            f"/conversation/{conv['id']}/messages", json={"body": "x"}, headers=eve_h
        )
    ).status_code == 404
    assert (
        await client.get(f"/message/{message['id']}/revisions", headers=eve_h)
    ).status_code == 404
    assert (
        await client.delete(f"/message/{message['id']}", headers=eve_h)
    ).status_code == 404


async def test_history_pages_backwards_with_a_cursor(client, db_session):
    _, alice_h = await _user(client, db_session)
    bob, _ = await _user(client, db_session)
    conv = await _dm(client, alice_h, bob["id"])
    for i in range(5):
        await _send(client, alice_h, conv["id"], f"m{i}")

    page = (
        await client.get(
            f"/conversation/{conv['id']}/messages?limit=3", headers=alice_h
        )
    ).json()
    assert [m["body"] for m in page["items"]] == ["m2", "m3", "m4"] and page[
        "has_more"
    ] is True
    older = (
        await client.get(
            f"/conversation/{conv['id']}/messages?limit=3&before_id={page['items'][0]['id']}",
            headers=alice_h,
        )
    ).json()
    assert [m["body"] for m in older["items"]] == ["m0", "m1"] and older[
        "has_more"
    ] is False


# --- edits and deletions ---


async def test_edits_keep_versions_and_deletes_hide_content(client, db_session):
    alice, alice_h = await _user(client, db_session)
    bob, bob_h = await _user(client, db_session)
    conv = await _dm(client, alice_h, bob["id"])
    message = await _send(client, alice_h, conv["id"], "Draft")

    assert (
        await client.put(f"/message/{message['id']}", json={"body": "x"}, headers=bob_h)
    ).status_code == 403
    edited = (
        await client.put(
            f"/message/{message['id']}", json={"body": "Final"}, headers=alice_h
        )
    ).json()
    assert edited["edited_at"] and edited["body"] == "Final"
    versions = (
        await client.get(f"/message/{message['id']}/revisions", headers=bob_h)
    ).json()
    assert [v["body"] for v in versions["items"]] == ["Draft"]

    assert (
        await client.delete(f"/message/{message['id']}", headers=bob_h)
    ).status_code == 403
    assert (
        await client.delete(f"/message/{message['id']}", headers=alice_h)
    ).status_code == 204
    item = (
        await client.get(f"/conversation/{conv['id']}/messages", headers=bob_h)
    ).json()["items"][0]
    assert (item["deleted"], item["body"], item["sender"]) == (True, None, None)
    assert (
        await client.get(f"/message/{message['id']}/revisions", headers=bob_h)
    ).status_code == 404
    assert (
        await client.put(
            f"/message/{message['id']}", json={"body": "back"}, headers=alice_h
        )
    ).status_code == 409


async def test_admins_read_deleted_content_outside_dms_only(client, db_session):
    _, admin_h = await _user(client, db_session, "admin")
    admin_id = (await client.get("/user/me", headers=admin_h)).json()["id"]
    member, member_h = await _user(client, db_session)
    group = (
        await client.post(
            "/conversation/group",
            json={"title": "Crew", "member_ids": [admin_id]},
            headers=member_h,
        )
    ).json()
    in_group = await _send(client, member_h, group["id"], "oops")
    dm = await _dm(client, member_h, admin_id)
    in_dm = await _send(client, member_h, dm["id"], "private oops")
    for m in (in_group, in_dm):
        await client.delete(f"/message/{m['id']}", headers=member_h)

    shown = (
        await client.get(
            f"/conversation/{group['id']}/messages?include_deleted=true",
            headers=admin_h,
        )
    ).json()
    assert shown["items"][0]["body"] == "oops"
    hidden = (
        await client.get(
            f"/conversation/{dm['id']}/messages?include_deleted=true", headers=admin_h
        )
    ).json()
    assert hidden["items"][0]["body"] is None
    plain = (
        await client.get(
            f"/conversation/{group['id']}/messages?include_deleted=true",
            headers=member_h,
        )
    ).json()
    assert plain["items"][0]["body"] is None
    assert (
        await client.get(f"/message/{in_dm['id']}/revisions", headers=admin_h)
    ).status_code == 404


async def test_admins_delete_others_messages_in_conversations_they_are_in(
    client, db_session
):
    admin, admin_h = await _user(client, db_session, "admin")
    _, member_h = await _user(client, db_session)
    group = (
        await client.post(
            "/conversation/group",
            json={"title": "Mod", "member_ids": [admin["id"]]},
            headers=member_h,
        )
    ).json()
    message = await _send(client, member_h, group["id"])
    assert (
        await client.delete(f"/message/{message['id']}", headers=admin_h)
    ).status_code == 204


# --- groups ---


async def test_groups_are_managed_by_their_owner_who_passes_it_on(client, db_session):
    owner, owner_h = await _user(client, db_session)
    a, a_h = await _user(client, db_session)
    b, b_h = await _user(client, db_session)
    c, _ = await _user(client, db_session)
    group = (
        await client.post(
            "/conversation/group",
            json={"title": "Band", "member_ids": [a["id"], b["id"]]},
            headers=owner_h,
        )
    ).json()
    assert group["my_role"] == "owner" and group["members_count"] == 3

    assert (
        await client.put(
            f"/conversation/{group['id']}", json={"title": "x"}, headers=a_h
        )
    ).status_code == 403
    renamed = await client.put(
        f"/conversation/{group['id']}", json={"title": "The Band"}, headers=owner_h
    )
    assert renamed.json()["title"] == "The Band"
    assert (
        await client.post(
            f"/conversation/{group['id']}/members/{c['id']}", headers=owner_h
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/conversation/{group['id']}/members/{c['id']}", headers=owner_h
        )
    ).status_code == 409
    assert (
        await client.delete(
            f"/conversation/{group['id']}/members/{c['id']}", headers=owner_h
        )
    ).status_code == 200

    assert (
        await client.post(f"/conversation/{group['id']}/leave", headers=owner_h)
    ).status_code == 204
    assert (await _conv(client, owner_h, group["id"])).status_code == 404
    assert (await _conv(client, a_h, group["id"])).json()[
        "my_role"
    ] == "owner"  # the longest-standing
    await client.post(f"/conversation/{group['id']}/leave", headers=a_h)
    await client.post(f"/conversation/{group['id']}/leave", headers=b_h)
    assert await db_session.get(Conversation, group["id"]) is None


async def test_dms_cannot_be_left_or_renamed(client, db_session):
    _, alice_h = await _user(client, db_session)
    bob, _ = await _user(client, db_session)
    dm = await _dm(client, alice_h, bob["id"])
    assert (
        await client.post(f"/conversation/{dm['id']}/leave", headers=alice_h)
    ).status_code == 409
    assert (
        await client.put(
            f"/conversation/{dm['id']}", json={"title": "x"}, headers=alice_h
        )
    ).status_code == 409


# --- event chats ---


async def test_event_chats_follow_registrations_and_staff(client, db_session):
    _, creator_h = await _user(client, db_session, "staff")
    helper, helper_h = await _user(client, db_session)
    _, guest_h = await _user(client, db_session)
    event = await _event(client, creator_h)
    conv_id = await _event_chat_id(db_session, event["id"])

    assert (await _conv(client, guest_h, conv_id)).status_code == 404
    await client.post(f"/event/{event['id']}/register", headers=guest_h)
    seen = (await _conv(client, guest_h, conv_id)).json()
    assert (
        seen["kind"] == "event"
        and seen["title"] == event["title"]
        and seen["can_post"] is False
    )
    assert (
        await client.post(
            f"/conversation/{conv_id}/messages", json={"body": "hi"}, headers=guest_h
        )
    ).status_code == 403

    await client.post(f"/event/{event['id']}/staff/{helper['id']}", headers=creator_h)
    assert (await _conv(client, helper_h, conv_id)).json()["can_post"] is True
    await _send(client, helper_h, conv_id, "Doors open at 8")

    await client.delete(f"/event/{event['id']}/register", headers=guest_h)
    assert (await _conv(client, guest_h, conv_id)).status_code == 404


async def test_a_deleted_events_chat_is_archived_read_only(client, db_session):
    _, admin_h = await _user(client, db_session, "admin")
    event = await _event(client, admin_h)
    conv_id = await _event_chat_id(db_session, event["id"])
    await _send(client, admin_h, conv_id, "Last call")

    assert (
        await client.delete(f"/event/{event['id']}", headers=admin_h)
    ).status_code == 204
    seen = (await _conv(client, admin_h, conv_id)).json()
    assert (
        seen["archived"] is True
        and seen["event_id"] is None
        and seen["can_post"] is False
    )
    assert (
        await client.post(
            f"/conversation/{conv_id}/messages", json={"body": "x"}, headers=admin_h
        )
    ).status_code == 409
    assert (
        await client.get(f"/conversation/{conv_id}/messages", headers=admin_h)
    ).json()["items"][0]["body"] == "Last call"


async def test_event_chats_archive_after_the_event_and_are_purged_later(
    client, db_session
):
    _, admin_h = await _user(client, db_session, "admin")
    event = await _event(client, admin_h)
    conv_id = await _event_chat_id(db_session, event["id"])

    await chat.archive_ended_event_chats(
        db_session, now=utcnow() + timedelta(days=6 + chat.EVENT_CHAT_ARCHIVE_DAYS)
    )
    conv = await db_session.get(Conversation, conv_id)
    await db_session.refresh(conv)
    assert conv.archived_at is not None

    while await chat.purge_archived_chats(
        db_session, 12, now=conv.archived_at + timedelta(days=30 * 12 + 1)
    ):
        pass
    assert await db_session.get(Conversation, conv_id) is None


# --- role channels ---


async def test_role_channels_follow_roles_and_only_admins_post(client, db_session):
    await chat.reconcile_all(db_session)
    staff, staff_h = await _user(client, db_session, "staff")
    _, member_h = await _user(client, db_session)
    _, admin_h = await _user(client, db_session, "admin")
    channel = (
        await db_session.execute(
            select(Conversation).where(
                Conversation.kind == "role", Conversation.title == "Staff"
            )
        )
    ).scalar_one()

    listed = [
        c["id"]
        for c in (await client.get("/conversation/?kind=role", headers=staff_h)).json()[
            "items"
        ]
    ]
    assert channel.id in listed
    assert (await _conv(client, member_h, channel.id)).status_code == 404
    assert (
        await client.post(
            f"/conversation/{channel.id}/messages", json={"body": "x"}, headers=staff_h
        )
    ).status_code == 403
    await _send(client, admin_h, channel.id, "Staff meeting at 6")

    revoked = await client.put(
        f"/user/{staff['id']}/roles", json={"roles": ["member"]}, headers=admin_h
    )
    assert revoked.status_code == 200, revoked.text
    assert (await _conv(client, staff_h, channel.id)).status_code == 404
    left = await db_session.get(ConversationMember, (channel.id, staff["id"]))
    assert left is None


# --- real time ---


async def test_messages_reach_every_members_channel(client, db_session, monkeypatch):
    sent = []

    async def fake_publish(channel, event, payload):
        sent.append((channel, event))
        return 1

    monkeypatch.setattr(chat, "publish", fake_publish)
    alice, alice_h = await _user(client, db_session)
    bob, _ = await _user(client, db_session)
    dm = await _dm(client, alice_h, bob["id"])
    message = await _send(client, alice_h, dm["id"])
    await client.delete(f"/message/{message['id']}", headers=alice_h)

    assert {
        (f"user:{alice['id']}", "message.created"),
        (f"user:{bob['id']}", "message.created"),
    } <= set(sent)
    assert (f"user:{bob['id']}", "message.deleted") in sent


# --- retention, export, erasure ---


async def test_deleted_content_is_purged_after_the_period(client, db_session):
    _, alice_h = await _user(client, db_session)
    bob, _ = await _user(client, db_session)
    dm = await _dm(client, alice_h, bob["id"])
    message = await _send(client, alice_h, dm["id"], "v1")
    await client.put(f"/message/{message['id']}", json={"body": "v2"}, headers=alice_h)
    await client.delete(f"/message/{message['id']}", headers=alice_h)

    assert (
        await chat.purge_deleted_messages(
            db_session, 30, now=utcnow() + timedelta(days=29)
        )
        == 0
    )
    assert (
        await chat.purge_deleted_messages(
            db_session, 30, now=utcnow() + timedelta(days=31)
        )
        >= 1
    )
    row = await db_session.get(Message, message["id"])
    await db_session.refresh(row)
    assert row.body is None
    assert (
        await db_session.scalar(
            select(func.count()).where(MessageRevision.message_id == message["id"])
        )
        == 0
    )


async def test_messages_are_deleted_after_the_retention_period(client, db_session):
    _, alice_h = await _user(client, db_session)
    bob, _ = await _user(client, db_session)
    dm = await _dm(client, alice_h, bob["id"])
    message = await _send(client, alice_h, dm["id"])
    while await chat.purge_old_messages(
        db_session, 24, now=utcnow() + timedelta(days=30 * 24 + 1)
    ):
        pass
    assert await db_session.get(Message, message["id"]) is None


async def test_the_export_has_my_conversations_and_only_my_messages(client, db_session):
    alice, alice_h = await _user(client, db_session)
    bob, bob_h = await _user(client, db_session)
    dm = await _dm(client, alice_h, bob["id"])
    mine = await _send(client, alice_h, dm["id"], "old")
    await client.put(f"/message/{mine['id']}", json={"body": "new"}, headers=alice_h)
    await _send(client, bob_h, dm["id"], "Bob's words")

    data = (await client.get("/user/me/export", headers=alice_h)).json()["messaging"]
    assert dm["id"] in [c["id"] for c in data["conversations"]]
    assert [m["body"] for m in data["messages"]] == ["new"]
    assert [r["body"] for r in data["messages"][0]["revisions"]] == ["old"]


async def test_erasure_empties_my_messages_and_passes_on_my_groups(client, db_session):
    leaving, leaving_h = await _user(client, db_session)
    friend, friend_h = await _user(client, db_session)
    dm = await _dm(client, leaving_h, friend["id"])
    said = await _send(client, leaving_h, dm["id"], "secret")
    await client.put(
        f"/message/{said['id']}", json={"body": "secret 2"}, headers=leaving_h
    )
    await _send(client, friend_h, dm["id"], "reply")
    group = (
        await client.post(
            "/conversation/group",
            json={"title": "Mine", "member_ids": [friend["id"]]},
            headers=leaving_h,
        )
    ).json()
    alone = (
        await client.post(
            "/conversation/group", json={"title": "Solo"}, headers=leaving_h
        )
    ).json()

    assert (await client.delete("/user/me", headers=leaving_h)).status_code == 204

    items = (
        await client.get(f"/conversation/{dm['id']}/messages", headers=friend_h)
    ).json()["items"]
    assert (items[0]["deleted"], items[0]["body"], items[0]["sender"]) == (
        True,
        None,
        None,
    )
    assert items[1]["body"] == "reply"
    # No one is left to read a new message in the DM.
    seen = (await _conv(client, friend_h, dm["id"])).json()
    assert seen["archived"] is True and seen["can_post"] is False
    again = await client.post(
        f"/conversation/{dm['id']}/messages", json={"body": "hello?"}, headers=friend_h
    )
    assert again.status_code == 409
    row = await db_session.get(Message, said["id"])
    await db_session.refresh(row)
    assert row.body is None and row.sender_id is None
    assert (
        await db_session.scalar(
            select(func.count()).where(MessageRevision.message_id == said["id"])
        )
        == 0
    )
    assert (await _conv(client, friend_h, group["id"])).json()["my_role"] == "owner"
    assert await db_session.get(Conversation, alone["id"]) is None
