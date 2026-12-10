"""F9: the activity feed — posts, audience, pins, event entries, comments,
reactions, images, notifications, real time, retention, export and erasure."""

import io
import itertools
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.core import app_files
from app.core import feed as feed_mod
from app.core.notifications import upsert_notification
from app.core.realtime import may_listen
from app.core.worker import utcnow
from app.db.models import (
    Notification,
    Post,
    PostComment,
    PostCommentRevision,
    PostImage,
    PostReaction,
    User,
)
from tests.test_roles import _auth, _grant, _register_and_login

_n = itertools.count()


@pytest.fixture(autouse=True)
def files(monkeypatch):
    """The admin Nextcloud as a dict: path → bytes."""
    store: dict[str, bytes] = {}

    async def put(path, data):
        store[path] = data

    async def get(path):
        return store[path]

    async def remove(path):
        store.pop(path, None)

    async def orphans(folder, known, older_than):
        return [p for p in store if p.startswith(folder) and p not in known]

    for name, fn in (
        ("put", put),
        ("get", get),
        ("remove", remove),
        ("orphans", orphans),
    ):
        monkeypatch.setattr(app_files, name, fn)
    return store


async def _user(client, db_session, *roles, prefix="feed"):
    user, tokens = await _register_and_login(client, f"{prefix}{next(_n)}")
    for role in roles:
        await _grant(db_session, user["id"], role)
    return user, _auth(tokens)


async def _post(client, headers, **overrides) -> dict:
    body = {"title": f"Post {next(_n)}", "body_md": "Hello **all**", **overrides}
    resp = await client.post("/feed/", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (64, 48), (200, 30, 30))
    exif = Image.Exif()
    exif[0x8825] = {2: (48.0, 51.0, 24.0), 1: "N"}  # GPSInfo
    exif[0x010F] = "SecretCam"  # Make
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif)
    return out.getvalue()


async def _upload(client, headers, data=None, name="photo.jpeg", url="/feed/images"):
    return await client.post(
        url,
        files={"file": (name, data or _jpeg_with_gps(), "image/jpeg")},
        headers=headers,
    )


def _ids(page: dict) -> list[int]:
    return [p["id"] for p in page["items"]]


async def _feed(client, headers, limit=200) -> dict:
    resp = await client.get(f"/feed/?limit={limit}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- posting ---


async def test_writers_post_and_members_read(client, db_session):
    author, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)

    post = await _post(client, staff)

    assert post["kind"] == "post" and post["author"]["id"] == author["id"]
    assert set(post["author"]) == {"id", "firstname", "name", "username"}
    assert (post["reactions"], post["my_reactions"], post["comment_count"]) == (
        {},
        [],
        0,
    )
    assert post["edited_at"] is None
    assert post["id"] in _ids(await _feed(client, member))
    assert (await client.get(f"/feed/{post['id']}", headers=member)).status_code == 200
    refused = await client.post("/feed/", json={"body_md": "Hi"}, headers=member)
    assert refused.status_code == 403


async def test_communication_writes_and_an_empty_body_is_refused(client, db_session):
    _, comm = await _user(client, db_session, "communication")
    await _post(client, comm)
    assert (
        await client.post("/feed/", json={"body_md": ""}, headers=comm)
    ).status_code == 422


async def test_role_restricted_posts_reach_only_that_role(client, db_session):
    author, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    _, comm = await _user(client, db_session, "communication")
    _, admin = await _user(client, db_session, "admin")

    post = await _post(
        client, staff, audience="roles", audience_roles=["communication"]
    )

    assert post["audience_roles"] == ["communication"]
    assert post["id"] not in _ids(await _feed(client, member))
    assert (await client.get(f"/feed/{post['id']}", headers=member)).status_code == 404
    for reader in (comm, admin, staff):  # the role, admins, the author
        assert post["id"] in _ids(await _feed(client, reader))
    page = await _feed(client, member, limit=1)
    assert page["total"] == (await _feed(client, member))["total"]  # filtered in SQL

    for bad in (
        {"audience": "roles"},
        {"audience": "roles", "audience_roles": ["nope"]},
    ):
        assert (
            await client.post("/feed/", json={"body_md": "x", **bad}, headers=staff)
        ).status_code == 422


async def test_authors_edit_their_posts_and_moderators_any(client, db_session):
    _, author = await _user(client, db_session, "staff")
    _, other_staff = await _user(client, db_session, "staff")
    _, comm = await _user(client, db_session, "communication")
    post = await _post(client, author)

    edited = await client.put(
        f"/feed/{post['id']}", json={"body_md": "Fixed"}, headers=author
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["body_md"] == "Fixed" and edited.json()["edited_at"]

    toggled = await client.put(
        f"/feed/{post['id']}", json={"comments_enabled": False}, headers=comm
    )
    assert toggled.status_code == 200 and toggled.json()["comments_enabled"] is False

    assert (
        await client.put(
            f"/feed/{post['id']}", json={"body_md": "x"}, headers=other_staff
        )
    ).status_code == 403
    assert (
        await client.delete(f"/feed/{post['id']}", headers=other_staff)
    ).status_code == 403
    assert (await client.delete(f"/feed/{post['id']}", headers=comm)).status_code == 204
    assert (await client.get(f"/feed/{post['id']}", headers=author)).status_code == 404


async def test_moderators_pin_and_pinned_posts_come_first(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, admin = await _user(client, db_session, "admin")
    first = await _post(client, staff)
    await _post(client, staff)

    assert (
        await client.post(f"/feed/{first['id']}/pin", headers=staff)
    ).status_code == 403
    pinned = await client.post(f"/feed/{first['id']}/pin", headers=admin)
    assert pinned.status_code == 200 and pinned.json()["pinned"] is True
    assert _ids(await _feed(client, staff))[0] == first["id"]

    await client.delete(
        f"/feed/{first['id']}/pin", headers=admin
    )  # no pin left for other tests
    assert (await client.get(f"/feed/{first['id']}", headers=staff)).json()[
        "pinned"
    ] is False


# --- automatic entries ---


async def test_a_new_event_appears_in_the_feed_and_leaves_with_it(client, db_session):
    creator, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    _, admin = await _user(client, db_session, "admin")
    start = datetime.now(timezone.utc) + timedelta(days=3)
    event = (
        await client.post(
            "/event/",
            json={
                "title": "Picnic",
                "start_date": start.isoformat(),
                "end_date": (start + timedelta(hours=2)).isoformat(),
                "registrations_limits": 5,
            },
            headers=staff,
        )
    ).json()

    entry = next(
        p
        for p in (await _feed(client, member))["items"]
        if p["event_id"] == event["id"]
    )
    assert entry["kind"] == "event" and entry["body_md"] is None
    assert entry["author"]["id"] == creator["id"]
    edit = await client.put(
        f"/feed/{entry['id']}", json={"body_md": "x"}, headers=admin
    )
    assert edit.status_code == 409

    assert (
        await client.delete(f"/event/{event['id']}", headers=admin)
    ).status_code == 204
    assert (await client.get(f"/feed/{entry['id']}", headers=member)).status_code == 404


# --- comments ---


async def test_comments_edits_keep_revisions_and_deletes_leave_a_placeholder(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    commenter, member = await _user(client, db_session)
    _, other = await _user(client, db_session)
    _, comm = await _user(client, db_session, "communication")
    post = await _post(client, staff)

    created = await client.post(
        f"/feed/{post['id']}/comments", json={"body": "First!"}, headers=member
    )
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    assert (
        await client.put(f"/feed/comment/{cid}", json={"body": "Hacked"}, headers=other)
    ).status_code == 403
    edited = await client.put(
        f"/feed/comment/{cid}", json={"body": "First, edited"}, headers=member
    )
    assert edited.json()["edited_at"]
    revisions = (
        await client.get(f"/feed/comment/{cid}/revisions", headers=other)
    ).json()
    assert [r["body"] for r in revisions["items"]] == ["First!"]
    assert (await client.get(f"/feed/{post['id']}", headers=other)).json()[
        "comment_count"
    ] == 1

    assert (
        await client.delete(f"/feed/comment/{cid}", headers=other)
    ).status_code == 403
    assert (
        await client.delete(f"/feed/comment/{cid}", headers=member)
    ).status_code == 204

    seen = (await client.get(f"/feed/{post['id']}/comments", headers=other)).json()[
        "items"
    ][0]
    assert (seen["deleted"], seen["body"], seen["author"]) == (True, None, None)
    moderated = (await client.get(f"/feed/{post['id']}/comments", headers=comm)).json()[
        "items"
    ][0]
    assert (
        moderated["body"] == "First, edited"
        and moderated["author"]["id"] == commenter["id"]
    )
    assert (
        await client.get(f"/feed/comment/{cid}/revisions", headers=other)
    ).status_code == 404
    assert (await client.get(f"/feed/{post['id']}", headers=other)).json()[
        "comment_count"
    ] == 0


async def test_moderators_delete_any_comment_and_authors_turn_comments_off(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    _, admin = await _user(client, db_session, "admin")
    post = await _post(client, staff)
    cid = (
        await client.post(
            f"/feed/{post['id']}/comments", json={"body": "Hm"}, headers=member
        )
    ).json()["id"]

    assert (
        await client.delete(f"/feed/comment/{cid}", headers=admin)
    ).status_code == 204
    await client.put(
        f"/feed/{post['id']}", json={"comments_enabled": False}, headers=staff
    )
    closed = await client.post(
        f"/feed/{post['id']}/comments", json={"body": "Hi"}, headers=member
    )
    assert closed.status_code == 409
    assert (
        await client.post(
            f"/feed/{post['id']}/comments", json={"body": "  "}, headers=staff
        )
    ).status_code in (409, 422)


async def test_restricted_posts_hide_their_comments_too(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    post = await _post(client, staff, audience="roles", audience_roles=["staff"])
    cid = (
        await client.post(
            f"/feed/{post['id']}/comments", json={"body": "Inside"}, headers=staff
        )
    ).json()["id"]

    assert (
        await client.get(f"/feed/{post['id']}/comments", headers=member)
    ).status_code == 404
    assert (
        await client.get(f"/feed/comment/{cid}/revisions", headers=member)
    ).status_code == 404
    assert (
        await client.post(
            f"/feed/{post['id']}/comments", json={"body": "x"}, headers=member
        )
    ).status_code == 404


async def test_the_author_gets_one_notification_per_post_for_comments(
    client, db_session
):
    author, staff = await _user(client, db_session, "staff")
    _, a = await _user(client, db_session)
    _, b = await _user(client, db_session)
    post = await _post(client, staff, title="Garden day")

    await client.post(
        f"/feed/{post['id']}/comments", json={"body": "Me too"}, headers=staff
    )
    await client.post(f"/feed/{post['id']}/comments", json={"body": "One"}, headers=a)
    first = (await client.get("/user/notification/", headers=staff)).json()["items"]
    await client.put(f"/user/notification/read/{first[0]['id']}", headers=staff)
    await client.post(f"/feed/{post['id']}/comments", json={"body": "Two"}, headers=b)

    notes = (await client.get("/user/notification/", headers=staff)).json()["items"]
    assert len(notes) == 1  # upserted, and none for the author's own comment
    assert notes[0]["id"] == first[0]["id"]
    assert notes[0]["read"] is False and "Garden day" in notes[0]["message"]
    assert notes[0]["link"] == f"/?post={post['id']}"


async def test_upsert_replaces_a_stale_notification_with_a_new_one(db_session):
    user = User(
        name="U",
        firstname="P",
        username=f"ups{next(_n)}",
        password="x",
        mail=f"ups{next(_n)}@e.com",
    )
    db_session.add(user)
    await db_session.commit()
    created: list[int] = []

    async def remember(nid):
        created.append(nid)

    first = await upsert_notification(
        db_session, user.id, "one", replaces=None, on_created=remember
    )
    same = await upsert_notification(
        db_session, user.id, "two", replaces=first, on_created=remember
    )
    fresh = await upsert_notification(
        db_session, user.id, "three", replaces=999999, on_created=remember
    )

    assert first == same and fresh != first and created == [first, fresh]
    assert (await db_session.get(Notification, first)).message == "two"


# --- reactions ---


async def test_reactions_count_once_per_person_and_show_who(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    reactor, member = await _user(client, db_session)
    post = await _post(client, staff)
    url = f"/feed/{post['id']}/reactions"

    assert (await client.put(f"{url}/👍", headers=member)).status_code == 204
    assert (await client.put(f"{url}/👍", headers=member)).status_code == 204
    assert (
        await client.put(f"{url}/❤", headers=member)
    ).status_code == 204  # no variation selector
    await client.put(f"{url}/👍", headers=staff)
    assert (await client.put(f"{url}/👎", headers=staff)).status_code == 204
    assert (await client.put(f"{url}/💩", headers=member)).status_code == 422

    seen = (await client.get(f"/feed/{post['id']}", headers=member)).json()
    assert seen["reactions"] == {"👍": 2, "👎": 1, "❤️": 1}
    assert sorted(seen["my_reactions"]) == sorted(["👍", "❤️"])
    who = (await client.get(f"{url}/❤️", headers=staff)).json()
    assert [m["id"] for m in who["items"]] == [reactor["id"]]

    assert (await client.delete(f"{url}/👍", headers=member)).status_code == 204
    assert (await client.get(f"/feed/{post['id']}", headers=member)).json()[
        "reactions"
    ]["👍"] == 1


# --- images ---


async def test_images_are_reencoded_without_metadata_and_attached(
    client, db_session, files
):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)

    up = await _upload(client, staff)
    assert up.status_code == 201, up.text
    image = up.json()
    assert image["content_type"] == "image/webp" and image["filename"] == "photo.webp"
    stored = Image.open(
        io.BytesIO(
            next(iter(v for k, v in files.items() if k.startswith("AssoCORE/Feed/")))
        )
    )
    assert not stored.getexif()  # no GPS, no camera
    # A draft is only its uploader's.
    assert (
        await client.get(f"/feed/image/{image['id']}", headers=member)
    ).status_code == 404
    assert (
        await client.get(f"/feed/image/{image['id']}", headers=staff)
    ).status_code == 200

    post = await _post(client, staff, image_ids=[image["id"]])
    assert [i["id"] for i in post["images"]] == [image["id"]]
    got = await client.get(f"/feed/image/{image['id']}", headers=member)
    assert got.status_code == 200 and got.headers["content-type"] == "image/webp"
    assert got.headers["x-content-type-options"] == "nosniff"

    removed = await client.put(
        f"/feed/{post['id']}", json={"image_ids": []}, headers=staff
    )
    assert removed.json()["images"] == [] and removed.json()["edited_at"]
    assert not any(k.startswith("AssoCORE/Feed/") for k in files)


async def test_images_follow_their_posts_audience_and_drafts_their_owner(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    _, other_staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    mine = (await _upload(client, staff)).json()

    stolen = await client.post(
        "/feed/", json={"body_md": "x", "image_ids": [mine["id"]]}, headers=other_staff
    )
    assert stolen.status_code == 422
    post = await _post(
        client,
        staff,
        audience="roles",
        audience_roles=["staff"],
        image_ids=[mine["id"]],
    )
    assert (
        await client.get(f"/feed/image/{mine['id']}", headers=member)
    ).status_code == 404
    assert (
        await client.get(f"/feed/image/{mine['id']}", headers=other_staff)
    ).status_code == 200

    added = await _upload(client, staff, url=f"/feed/{post['id']}/images")
    assert added.status_code == 201
    assert (
        len((await client.get(f"/feed/{post['id']}", headers=staff)).json()["images"])
        == 2
    )


async def test_images_are_reencoded_off_the_event_loop(
    client, db_session, files, monkeypatch
):
    # Re-encoding takes up to a second: on the event loop it would freeze every
    # other request meanwhile.
    import threading

    from app.routes import feed as feed_routes

    threads = []
    real = feed_routes.reencode

    def spy(*args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(feed_routes, "reencode", spy)
    _, staff = await _user(client, db_session, "staff")

    assert (await _upload(client, staff)).status_code == 201
    assert threads == [False]


async def test_uploads_that_are_not_images_are_refused(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    assert (
        await _upload(client, staff, data=b"<svg onload=alert(1)>")
    ).status_code == 422
    assert (await _upload(client, member)).status_code == 403


# --- real time ---


async def test_feed_topics_follow_the_readers_roles(db_session, client):
    user, _ = await _user(client, db_session, "staff")
    staff = (
        await db_session.execute(select(User).where(User.id == user["id"]))
    ).scalar_one()
    await db_session.refresh(staff, ["roles"])
    assert await may_listen(db_session, staff, "feed:all")
    assert await may_listen(db_session, staff, "feed:staff")
    assert not await may_listen(db_session, staff, "feed:communication")


async def test_a_post_is_announced_on_its_audiences_topics(
    client, db_session, monkeypatch
):
    sent = []

    async def fake_publish(channel, event, payload):
        sent.append((channel, event))
        return 1

    monkeypatch.setattr(feed_mod, "publish", fake_publish)
    author, staff = await _user(client, db_session, "staff")
    await _post(client, staff, audience="roles", audience_roles=["communication"])

    assert set(sent) == {
        ("feed:communication", "post.created"),
        ("feed:admin", "post.created"),
        (f"user:{author['id']}", "post.created"),
    }


# --- retention ---


async def test_old_posts_go_with_everything_attached(client, db_session, files):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    image = (await _upload(client, staff)).json()
    post = await _post(client, staff, image_ids=[image["id"]])
    await client.post(
        f"/feed/{post['id']}/comments", json={"body": "c"}, headers=member
    )
    await client.put(f"/feed/{post['id']}/reactions/🎉", headers=member)

    later = utcnow() + timedelta(days=30 * 24 + 1)
    while await feed_mod.purge_posts(db_session, 24, now=later):
        pass

    assert await db_session.get(Post, post["id"]) is None
    for model in (PostComment, PostReaction, PostImage):
        left = await db_session.scalar(
            select(func.count()).select_from(model).where(model.post_id == post["id"])
        )
        assert left == 0
    assert not any(k.startswith("AssoCORE/Feed/") for k in files)


async def test_deleted_comments_lose_their_content_after_the_period(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    post = await _post(client, staff)
    cid = (
        await client.post(
            f"/feed/{post['id']}/comments", json={"body": "v1"}, headers=staff
        )
    ).json()["id"]
    await client.put(f"/feed/comment/{cid}", json={"body": "v2"}, headers=staff)
    await client.delete(f"/feed/comment/{cid}", headers=staff)

    assert (
        await feed_mod.purge_deleted_comments(
            db_session, 30, now=utcnow() + timedelta(days=29)
        )
        == 0
    )
    assert (
        await feed_mod.purge_deleted_comments(
            db_session, 30, now=utcnow() + timedelta(days=31)
        )
        >= 1
    )

    comment = await db_session.get(PostComment, cid)
    await db_session.refresh(comment)
    assert comment.body is None and comment.deleted_at is not None
    left = await db_session.scalar(
        select(func.count())
        .select_from(PostCommentRevision)
        .where(PostCommentRevision.comment_id == cid)
    )
    assert left == 0


async def test_unpublished_images_are_swept_and_stray_files_reconciled(
    client, db_session, files
):
    _, staff = await _user(client, db_session, "staff")
    draft = (await _upload(client, staff)).json()
    files["AssoCORE/Feed/stray.jpg"] = b"left behind"

    assert (
        await feed_mod.sweep_draft_images(db_session, now=utcnow() + timedelta(hours=1))
        == 0
    )
    assert (
        await feed_mod.sweep_draft_images(
            db_session, now=utcnow() + timedelta(hours=25)
        )
        >= 1
    )
    assert await db_session.get(PostImage, draft["id"]) is None
    await feed_mod.reconcile_files(db_session)
    assert "AssoCORE/Feed/stray.jpg" not in files


# --- export and erasure ---


async def test_the_export_has_the_users_posts_comments_and_reactions(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    post = await _post(client, staff, title="Mine")
    cid = (
        await client.post(
            f"/feed/{post['id']}/comments", json={"body": "old"}, headers=staff
        )
    ).json()["id"]
    await client.put(f"/feed/comment/{cid}", json={"body": "new"}, headers=staff)
    await client.put(f"/feed/{post['id']}/reactions/😮", headers=staff)

    feed = (await client.get("/user/me/export", headers=staff)).json()["feed"]

    assert [p["title"] for p in feed["posts"]] == ["Mine"]
    assert feed["comments"][0]["body"] == "new"
    assert [r["body"] for r in feed["comments"][0]["revisions"]] == ["old"]
    assert feed["reactions"] == [{"post_id": post["id"], "emoji": "😮"}]


async def test_erasure_removes_comments_and_reactions_and_keeps_posts_anonymous(
    client, db_session
):
    leaving, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    post = await _post(client, staff)
    other = await _post(client, staff)
    await client.post(
        f"/feed/{other['id']}/comments", json={"body": "stays"}, headers=member
    )
    cid = (
        await client.post(
            f"/feed/{post['id']}/comments", json={"body": "mine"}, headers=staff
        )
    ).json()["id"]
    await client.put(f"/feed/comment/{cid}", json={"body": "mine 2"}, headers=staff)
    await client.put(f"/feed/{post['id']}/reactions/👍", headers=staff)
    draft = (await _upload(client, staff)).json()

    assert (await client.delete("/user/me", headers=staff)).status_code == 204

    seen = (await client.get(f"/feed/{post['id']}", headers=member)).json()
    assert seen["author"] is None and seen["reactions"] == {}
    assert seen["comment_count"] == 0
    assert await db_session.get(PostComment, cid) is None
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(PostCommentRevision)
            .where(PostCommentRevision.comment_id == cid)
        )
        == 0
    )
    assert await db_session.get(PostImage, draft["id"]) is None
    assert (await client.get(f"/feed/{other['id']}", headers=member)).json()[
        "comment_count"
    ] == 1
    assert leaving["id"] not in [
        r for (r,) in (await db_session.execute(select(PostReaction.user_id))).all()
    ]
