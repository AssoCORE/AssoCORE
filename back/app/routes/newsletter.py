"""The logged-in user's own newsletter consent (F5)."""

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.newsletter import (
    CURRENT_WORDING,
    NEWSLETTER_CONSENT_WORDING,
    latest_consent,
    set_user_consent,
)
from app.db import get_session
from app.db.models import User
from app.schemas.newsletter import ConsentWording, SubscriptionOut, SubscriptionUpdate

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/newsletter", tags=["newsletter"], dependencies=[Depends(get_current_user)]
)


async def _subscription(session: AsyncSession, user_id: int) -> SubscriptionOut:
    latest = await latest_consent(session, user_id=user_id)
    return SubscriptionOut(
        subscribed=latest is not None and latest.action == "opt_in",
        since=latest.created_at if latest else None,
        wording=ConsentWording(
            version=CURRENT_WORDING, text=NEWSLETTER_CONSENT_WORDING[CURRENT_WORDING]
        ),
    )


@router.get("/subscription", response_model=SubscriptionOut, summary="Your newsletter consent")
async def get_subscription(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)
):
    return await _subscription(session, user.id)


@router.put(
    "/subscription",
    response_model=SubscriptionOut,
    summary="Subscribe to or unsubscribe from the newsletter",
)
async def put_subscription(
    body: SubscriptionUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if await set_user_consent(session, user.id, body.subscribed, "profile"):
        await session.commit()
        log.info("User %d set their newsletter consent", user.id)
    return await _subscription(session, user.id)
