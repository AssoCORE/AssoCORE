"""The real-time channel: redis pub/sub in, Server-Sent Events out (P1, #216)."""

import itertools
import json
import time

import fakeredis
import jwt
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core import realtime, redis_client
from app.core.notifications import notify
from app.core.realtime import (
    CHANNEL_PREFIX,
    UnknownTopic,
    may_listen,
    open_subscription,
    publish,
    stream,
    user_channel,
)
from app.core.security import ALGORITHM, SECRET_KEY
from tests.helpers import register

_counter = itertools.count(1)


def _parse(chunk: str) -> tuple[str, dict] | None:
    """('event', data) from one SSE frame, or None for comments and `retry:`."""
    event = data = None
    for line in chunk.strip().splitlines():
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            data = json.loads(line[6:])
    return (event, data) if event else None


async def _next_event(gen) -> tuple[str, dict]:
    while True:
        parsed = _parse(await anext(gen))
        if parsed:
            return parsed


async def _open(channels: list[str], expires_in: float = 60):
    pubsub = await open_subscription(channels)
    gen = stream(pubsub, channels, time.time() + expires_in, user_id=1)
    assert (await _next_event(gen))[0] == "ready"
    return gen


@pytest.fixture
def topics(monkeypatch):
    """Register test topic kinds for one test only."""
    monkeypatch.setattr(realtime, "_topics", {})
    return realtime.topic


# --- publish and receive ---


async def test_an_event_reaches_the_users_stream():
    gen = await _open([user_channel(7)])
    assert await publish(user_channel(7), "hello", {"n": 1}) == 1
    assert await _next_event(gen) == ("hello", {"n": 1})
    await gen.aclose()


async def test_a_publish_on_another_replica_is_received(fake_shared_redis):
    # Two backend pods: each has its own redis client on the same redis server.
    gen = await _open([user_channel(8)])
    other_pod = fakeredis.FakeAsyncRedis(server=fake_shared_redis, decode_responses=True)
    await other_pod.publish(
        CHANNEL_PREFIX + user_channel(8),
        json.dumps({"event": "message", "data": {"conversation_id": 3}}),
    )
    assert await _next_event(gen) == ("message", {"conversation_id": 3})
    await gen.aclose()


async def test_a_stream_only_gets_its_own_channels():
    gen = await _open([user_channel(9)])
    await publish(user_channel(10), "not-for-you", {})
    await publish(user_channel(9), "for-you", {})
    assert (await _next_event(gen))[0] == "for-you"
    await gen.aclose()


async def test_publish_never_raises_when_redis_is_down(monkeypatch):
    class Down:
        async def publish(self, *args):
            raise RedisConnectionError("down")

    monkeypatch.setattr(redis_client, "_client", Down())
    assert await publish(user_channel(1), "x", {}) == 0


# --- stream lifecycle ---


async def test_the_stream_ends_at_the_tokens_expiry():
    pubsub = await open_subscription([user_channel(11)])
    gen = stream(pubsub, [user_channel(11)], time.time() + 0.3, user_id=11)
    frames = [chunk async for chunk in gen]  # finishes on its own
    events = [p[0] for p in map(_parse, frames) if p]
    assert events == ["ready", "expired"]
    assert frames[0].startswith("retry: ")


async def test_an_idle_stream_sends_pings(monkeypatch):
    monkeypatch.setattr(realtime, "PING_SECONDS", 0.05)
    monkeypatch.setattr(realtime, "_READ_SECONDS", 0.05)
    gen = await _open([user_channel(12)])
    chunks = [await anext(gen) for _ in range(2)]
    assert ": ping\n\n" in chunks
    await gen.aclose()


async def test_closing_the_stream_unsubscribes(fake_shared_redis):
    gen = await _open([user_channel(13)])
    await gen.aclose()  # what Starlette does when the client disconnects
    assert await publish(user_channel(13), "x", {}) == 0


# --- topics ---


async def test_topics_are_refused_unless_a_feature_registered_them(topics):
    with pytest.raises(UnknownTopic):
        await may_listen(None, None, "poll:1")
    with pytest.raises(UnknownTopic):
        await may_listen(None, None, "nonsense")


async def test_a_registered_topic_asks_its_guard(topics):
    @topics("poll")
    async def can_see_poll(session, user, ident):
        return ident == "1"

    assert await may_listen(None, None, "poll:1") is True
    assert await may_listen(None, None, "poll:2") is False


# --- notifications ---


async def test_a_notification_sends_a_live_hint(client, db_session):
    user, _ = await _register(client)
    gen = await _open([user_channel(user["id"])])

    assert await notify(db_session, user["id"], "Hello")

    event, data = await _next_event(gen)
    assert event == "notification"
    assert isinstance(data["id"], int)
    assert data == {"id": data["id"]}  # only the ID: the content stays in the API
    await gen.aclose()


# --- the endpoint ---


async def _register(client) -> tuple[dict, dict]:
    n = next(_counter)
    payload = {
        "name": "RT",
        "firstname": "Test",
        "username": f"rt_{n}",
        "password": "Test@1234!",
        "mail": f"rt_{n}@example.com",
    }
    user = (await register(client, payload)).json()
    tokens = (
        await client.post(
            "/user/login",
            json={"username": payload["username"], "password": payload["password"]},
        )
    ).json()
    return user, {"Authorization": f"Bearer {tokens['access_token']}"}


def _short_token(user_id: int, seconds: float) -> dict:
    token = jwt.encode(
        {
            "sub": str(user_id),
            "typ": "access",
            "jti": f"rt-test-{user_id}-{time.time()}",
            "exp": int(time.time() + seconds),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )
    return {"Authorization": f"Bearer {token}"}


async def test_the_endpoint_streams_until_the_token_expires(client):
    user, _ = await _register(client)

    resp = await client.get(
        "/realtime/stream", headers=_short_token(user["id"], 1.5), timeout=10
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    events = [p[0] for p in map(_parse, resp.text.split("\n\n")) if p]
    assert events == ["ready", "expired"]


async def test_the_endpoint_needs_a_token(client):
    assert (await client.get("/realtime/stream")).status_code in (401, 403)


async def test_unknown_and_forbidden_topics_are_refused(client, topics):
    @topics("poll")
    async def only_poll_1(session, user, ident):
        return ident == "1"

    _, headers = await _register(client)
    unknown = await client.get("/realtime/stream?topic=chat:1", headers=headers)
    assert unknown.status_code == 422
    forbidden = await client.get("/realtime/stream?topic=poll:2", headers=headers)
    assert forbidden.status_code == 403


async def test_the_endpoint_answers_503_without_redis(client, monkeypatch):
    _, headers = await _register(client)

    async def _down(channels):
        raise RedisConnectionError("down")

    monkeypatch.setattr("app.routes.realtime.open_subscription", _down)
    assert (await client.get("/realtime/stream", headers=headers)).status_code == 503


async def test_a_notification_sent_by_an_admin_sends_a_live_hint(client, db_session):
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.db.models import Role, User

    admin, admin_headers = await _register(client)
    me = (
        await db_session.execute(
            select(User).options(selectinload(User.roles)).where(User.id == admin["id"])
        )
    ).scalar_one()
    me.roles.append(
        (await db_session.execute(select(Role).where(Role.name == "admin"))).scalar_one()
    )
    await db_session.commit()
    target, _ = await _register(client)
    gen = await _open([user_channel(target["id"])])

    resp = await client.post(
        "/user/notification/",
        json={"user_id": target["id"], "message": "From the office"},
        headers=admin_headers,
    )

    assert resp.status_code == 201
    assert await _next_event(gen) == ("notification", {"id": resp.json()["id"]})
    await gen.aclose()
