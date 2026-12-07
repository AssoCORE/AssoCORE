"""One message (F6): edit, delete, earlier versions.

Authors edit and delete their own messages. Admins delete any message in a
conversation they are in, and read deleted content outside DMs only.
"""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import messaging as chat
from app.core.dependencies import get_current_user
from app.core.pagination import limit_param, offset_param, paginate
from app.db.database import get_session
from app.db.models import Conversation, Message, MessageRevision, User
from app.routes.conversations import conversation_for, message_out
from app.schemas.classes import Page
from app.schemas.messaging import MessageIn, MessageOut, RevisionOut

log = logging.getLogger(__name__)

router = APIRouter(prefix="/message", tags=["message"])


async def _message(
    session: AsyncSession, message_id: int, user: User
) -> tuple[Message, Conversation]:
    message = await session.get(Message, message_id)
    if message is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Message not found"
        )
    conv, _ = await conversation_for(session, message.conversation_id, user)
    return message, conv


@router.put("/{message_id}", response_model=MessageOut, summary="Edit my message")
async def edit(
    message_id: int,
    body: MessageIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    message, conv = await _message(session, message_id, current_user)
    if message.sender_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your message"
        )
    if message.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Message deleted"
        )
    if conv.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This conversation is archived"
        )
    if body.body != message.body:
        session.add(
            MessageRevision(
                message_id=message.id,
                body=message.body or "",
                created_at=message.edited_at or message.created_at,
            )
        )
        message.body = body.body
        message.edited_at = datetime.now(timezone.utc)
        await session.commit()
        await chat.tell_members(
            session,
            conv.id,
            "message.updated",
            {"conversation_id": conv.id, "message_id": message.id},
        )
    return message_out(message)


@router.delete(
    "/{message_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a message"
)
async def remove(
    message_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    message, conv = await _message(session, message_id, current_user)
    if message.sender_id != current_user.id and not chat.is_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your message"
        )
    if message.deleted_at is None:
        message.deleted_at, message.deleted_by = (
            datetime.now(timezone.utc),
            current_user.id,
        )
        await session.commit()
        log.info("User %d deleted message %d", current_user.id, message_id)
        await chat.tell_members(
            session,
            conv.id,
            "message.deleted",
            {"conversation_id": conv.id, "message_id": message.id},
        )


@router.get(
    "/{message_id}/revisions",
    response_model=Page[RevisionOut],
    summary="A message's earlier versions, oldest first",
)
async def revisions(
    message_id: int,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    message, conv = await _message(session, message_id, current_user)
    if message.deleted_at is not None and not chat.sees_deleted(conv, current_user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Message not found"
        )
    stmt = (
        select(MessageRevision)
        .where(MessageRevision.message_id == message.id)
        .order_by(MessageRevision.created_at, MessageRevision.id)
    )
    return await paginate(session, stmt, limit, offset)
