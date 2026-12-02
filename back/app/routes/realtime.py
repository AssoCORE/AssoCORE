"""The real-time event stream (P1): Server-Sent Events, see core/realtime.py."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import bearer, get_current_user
from app.core.realtime import (
    UnknownTopic,
    may_listen,
    open_subscription,
    stream,
    user_channel,
)
from app.core.security import decode_token
from app.db import get_session
from app.db.models import User

router = APIRouter(prefix="/realtime", tags=["realtime"])

MAX_TOPICS = 20


@router.get(
    "/stream",
    summary="Server-Sent Events for the current user, until their token expires",
    response_class=StreamingResponse,
)
async def stream_events(
    topic: list[str] = Query(
        default=[],
        description="Topics to follow as well as your own events, e.g. `poll:12`",
    ),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if len(topic) > MAX_TOPICS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"At most {MAX_TOPICS} topics per stream",
        )
    topics = list(dict.fromkeys(topic))
    for name in topics:
        try:
            allowed = await may_listen(session, current_user, name)
        except UnknownTopic:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown topic: {name}",
            )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Not allowed to follow {name}",
            )

    user_id = current_user.id
    # The token was validated by get_current_user; only its expiry is needed.
    expires_at = decode_token(credentials.credentials)["exp"]
    # Hand the DB connection back now: the session would otherwise stay open
    # (and hold a pooled connection) for the stream's whole life, up to 15 min.
    await session.close()

    channels = [user_channel(user_id), *topics]
    try:
        pubsub = await open_subscription(channels)
    except RedisError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Real-time service unavailable",
        )

    return StreamingResponse(
        stream(pubsub, channels, expires_at, user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # Tell nginx-style proxies not to buffer the stream.
            "X-Accel-Buffering": "no",
        },
    )
