"""Real-time events: redis pub/sub in, Server-Sent Events out (P1).

The browser never talks to FastAPI, so this is SSE rather than WebSocket: the
Next.js server opens `GET /realtime/stream` with the user's token and pipes it
to the browser, and the Flutter app opens it directly. Clients send through the
ordinary REST routes.

Publishing, from anywhere in the backend, after the work is committed::

    await publish(user_channel(user.id), "notification", {"id": n.id})
    await publish("poll:12", "poll_results", {"poll_id": 12})

Events are **hints**: a small payload (IDs, counters), never the only copy of
the data. There is no replay, so after a reconnect a client refetches what it
shows over REST. `publish()` never raises: like a notification, a missed hint
must not fail the request that caused it.

Channels:
- `user:{id}`: everything aimed at one person. Every stream listens to its own.
- topics, `<kind>:<id>` (`poll:12`, `conversation:3`): a stream asks for them with
  `?topic=`, and the feature that owns the kind decides who may listen, through
  `@topic("poll")`. An unregistered kind is refused.

Redis carries the events between backend replicas, so a publish on one pod
reaches a stream held by another.
"""

import asyncio
import json
import logging
import os
import time
from typing import Any, AsyncIterator, Awaitable, Callable

from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import redis_client

CHANNEL_PREFIX = "assocore:rt:"
# Idle proxies (Traefik, the Next.js server, mobile networks) drop silent
# connections; a comment line every PING_SECONDS keeps them open.
PING_SECONDS = float(os.getenv("REALTIME_PING_SECONDS", "20"))
# How long one redis read waits: below the client's 2 s socket timeout, and the
# granularity at which pings and the expiry are checked.
_READ_SECONDS = 1.0

log = logging.getLogger(__name__)


# "Connected" (F6 offline notifications): an open stream keeps this key alive,
# refreshed every ping, expiring about two pings after the last stream closes.
PRESENCE_PREFIX = "presence:"
PRESENCE_TTL_SECONDS = int(2 * PING_SECONDS + 5)


async def mark_present(user_id: int) -> None:
    try:
        await redis_client.get_redis().set(
            f"{PRESENCE_PREFIX}{user_id}", 1, ex=PRESENCE_TTL_SECONDS
        )
    except RedisError:
        pass


async def online(user_ids: list[int]) -> set[int]:
    """Who among `user_ids` has a stream open. Nobody when redis is down: an
    extra notification is the worst case."""
    if not user_ids:
        return set()
    try:
        values = await redis_client.get_redis().mget(
            [f"{PRESENCE_PREFIX}{u}" for u in user_ids]
        )
    except RedisError:
        return set()
    return {u for u, v in zip(user_ids, values) if v is not None}


def user_channel(user_id: int) -> str:
    return f"user:{user_id}"


# ---------------------------------------------------------------------------
# Topics: who may listen to what
# ---------------------------------------------------------------------------

TopicGuard = Callable[[AsyncSession, Any, str], Awaitable[bool]]
_topics: dict[str, TopicGuard] = {}


def topic(kind: str):
    """Register who may listen to `<kind>:<id>` topics.

    The guard gets (session, user, id) and returns whether the user may listen.
    """

    def decorate(guard: TopicGuard) -> TopicGuard:
        if kind in _topics:
            raise ValueError(f"Topic kind {kind!r} is already registered")
        _topics[kind] = guard
        return guard

    return decorate


class UnknownTopic(ValueError):
    pass


async def may_listen(session: AsyncSession, user, name: str) -> bool:
    """Whether `user` may subscribe to topic `name`. Raises UnknownTopic."""
    kind, sep, ident = name.partition(":")
    guard = _topics.get(kind)
    if not sep or not ident or guard is None:
        raise UnknownTopic(name)
    return await guard(session, user, ident)


# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------


async def publish(channel: str, event: str, payload: dict) -> int:
    """Send `event` to every stream listening on `channel`. Returns how many
    streams received it (0 when none, or when redis is down). Never raises."""
    message = json.dumps({"event": event, "data": payload}, default=str)
    try:
        return await redis_client.get_redis().publish(CHANNEL_PREFIX + channel, message)
    except RedisError:
        log.warning("Real-time publish of %s failed", event)
        return 0


# ---------------------------------------------------------------------------
# Streaming
# ---------------------------------------------------------------------------


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def open_subscription(channels: list[str]):
    """Subscribe before the response starts, so a redis outage is a clean 503
    rather than a stream that dies at once. Raises RedisError."""
    pubsub = redis_client.get_redis().pubsub(ignore_subscribe_messages=True)
    try:
        await pubsub.subscribe(*(CHANNEL_PREFIX + c for c in channels))
    except BaseException:
        await pubsub.aclose()
        raise
    return pubsub


async def stream(
    pubsub, channels: list[str], expires_at: float, user_id: int
) -> AsyncIterator[str]:
    """The SSE body: `ready`, then every event published to `channels`, with
    pings, until `expires_at` (the token's `exp`), when it ends with `expired`.

    Ending at the token's expiry is what stops a revoked or logged-out token from
    listening forever: the client reconnects with a fresh token.
    """
    last_write = last_presence = time.monotonic()
    await mark_present(user_id)
    try:
        yield "retry: 3000\n\n"
        yield sse("ready", {"channels": channels})
        while True:
            if time.time() >= expires_at:
                yield sse("expired", {})
                return
            try:
                message = await pubsub.get_message(timeout=_READ_SECONDS)
            except RedisError:
                log.warning("Real-time stream for user %d lost redis", user_id)
                return
            if message and message.get("type") == "message":
                try:
                    body = json.loads(message["data"])
                    yield sse(body["event"], body["data"])
                    last_write = time.monotonic()
                except (ValueError, KeyError, TypeError):
                    log.warning("Dropped a malformed real-time message")
                continue
            if time.monotonic() - last_presence >= PING_SECONDS:
                await mark_present(user_id)
                last_presence = time.monotonic()
            if time.monotonic() - last_write >= PING_SECONDS:
                yield ": ping\n\n"
                last_write = time.monotonic()
            else:
                # get_message returns at once when nothing is pending on some
                # clients; never spin.
                await asyncio.sleep(0)
    finally:
        # Runs on expiry, on redis loss, and when the client disconnects
        # (Starlette cancels the generator).
        try:
            await pubsub.unsubscribe()
            await pubsub.aclose()
        except Exception:
            pass
