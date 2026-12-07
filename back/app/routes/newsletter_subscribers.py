"""External newsletter subscribers, for newsletter senders (F5).

Subscribers have no account, so their access and erasure requests arrive by
email and are answered from here.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_roles
from app.core.newsletter import delete_subscriber
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import NEWSLETTER_SENDERS
from app.db import get_session
from app.db.models import NewsletterSubscriber, User
from app.schemas.classes import Page
from app.schemas.newsletter import SubscriberOut

log = logging.getLogger(__name__)

sender = require_roles(*NEWSLETTER_SENDERS)
router = APIRouter(
    prefix="/newsletter/subscribers",
    tags=["newsletter"],
    dependencies=[Depends(sender)],
)


@router.get("/", response_model=Page[SubscriberOut], summary="List external subscribers")
async def list_subscribers(
    q: str | None = Query(default=None, max_length=255, description="Part of an email or name"),
    status_: str | None = Query(default=None, alias="status", pattern="^(pending|active)$"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(NewsletterSubscriber).order_by(
        NewsletterSubscriber.created_at.desc(), NewsletterSubscriber.id.desc()
    )
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(NewsletterSubscriber.email.ilike(like), NewsletterSubscriber.name.ilike(like))
        )
    if status_:
        stmt = stmt.where(NewsletterSubscriber.status == status_)
    return await paginate(session, stmt, limit, offset)


@router.delete(
    "/{subscriber_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a subscriber and their consent history (an erasure request)",
)
async def remove_subscriber(
    subscriber_id: int,
    actor: User = Depends(sender),
    session: AsyncSession = Depends(get_session),
):
    if not await delete_subscriber(session, subscriber_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Subscriber not found")
    log.info("User %d deleted newsletter subscriber %d", actor.id, subscriber_id)
