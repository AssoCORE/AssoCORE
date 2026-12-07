"""Conversations (F6): lists, DMs, groups, members, history and read cursors.

Membership is checked on every request (`core/messaging.py`
`check_membership()`); a non-member gets 404, as if the conversation didn't
exist. Message edits, deletions and revisions are in `routes/messages.py`.
"""

import logging
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import messaging as chat
from app.core.dependencies import get_current_user
from app.core.pagination import limit_param, offset_param, paginate
from app.db.database import get_session
from app.db.models import Conversation, ConversationMember, Message, User
from app.schemas.classes import Page
from app.schemas.members import MemberCard
from app.schemas.messaging import (
    ConversationMemberOut,
    ConversationOut,
    DirectIn,
    GroupIn,
    MessageIn,
    MessageOut,
    MessagePage,
    ReadIn,
    RenameIn,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/conversation", tags=["conversation"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
    )


async def conversation_for(
    session: AsyncSession, conv_id: int, user: User
) -> tuple[Conversation, ConversationMember]:
    conv = await session.get(Conversation, conv_id)
    if conv is None:
        raise _not_found()
    membership = await chat.check_membership(session, conv, user)
    if membership is None:
        raise _not_found()
    return conv, membership


def message_out(m: Message, show_deleted: bool = False) -> MessageOut:
    deleted = m.deleted_at is not None
    show = not deleted or show_deleted
    return MessageOut(
        id=m.id,
        conversation_id=m.conversation_id,
        sender=MemberCard.model_validate(m.sender) if m.sender and show else None,
        body=m.body if show else None,
        deleted=deleted,
        created_at=m.created_at,
        edited_at=m.edited_at,
    )


async def _outs(
    session: AsyncSession, convs: list[Conversation], user: User
) -> list[ConversationOut]:
    ids = [c.id for c in convs]
    if not ids:
        return []
    mine = {
        m.conversation_id: m
        for m in (
            await session.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id.in_(ids),
                    ConversationMember.user_id == user.id,
                )
            )
        ).scalars()
    }
    unread = dict(
        (
            await session.execute(
                select(Message.conversation_id, func.count())
                .join(
                    ConversationMember,
                    and_(
                        ConversationMember.conversation_id == Message.conversation_id,
                        ConversationMember.user_id == user.id,
                    ),
                )
                .where(
                    Message.conversation_id.in_(ids),
                    Message.id
                    > func.coalesce(ConversationMember.last_read_message_id, 0),
                    or_(Message.sender_id.is_(None), Message.sender_id != user.id),
                    Message.deleted_at.is_(None),
                )
                .group_by(Message.conversation_id)
            )
        ).all()
    )
    latest = (
        select(func.max(Message.id))
        .where(Message.conversation_id.in_(ids))
        .group_by(Message.conversation_id)
    )
    last = {
        m.conversation_id: m
        for m in (
            await session.execute(select(Message).where(Message.id.in_(latest)))
        ).scalars()
    }
    counts = dict(
        (
            await session.execute(
                select(ConversationMember.conversation_id, func.count())
                .where(ConversationMember.conversation_id.in_(ids))
                .group_by(ConversationMember.conversation_id)
            )
        ).all()
    )
    direct = [c.id for c in convs if c.kind == "direct"]
    others: dict[int, User] = {}
    if direct:
        for conv_id, other in await session.execute(
            select(ConversationMember.conversation_id, User)
            .join(User, User.id == ConversationMember.user_id)
            .where(
                ConversationMember.conversation_id.in_(direct),
                ConversationMember.user_id != user.id,
            )
        ):
            others[conv_id] = other

    out = []
    for c in convs:
        other = others.get(c.id)
        out.append(
            ConversationOut(
                id=c.id,
                kind=c.kind,
                title=c.title,
                other_member=MemberCard.model_validate(other) if other else None,
                event_id=c.event_id,
                role=c.role.name if c.role else None,
                my_role=mine[c.id].role if c.id in mine else "member",
                members_count=counts.get(c.id, 0),
                archived=c.archived_at is not None,
                can_post=await chat.can_post(session, c, user),
                unread_count=unread.get(c.id, 0),
                last_message=message_out(last[c.id]) if c.id in last else None,
                last_activity=c.last_message_at or c.created_at,
            )
        )
    return out


async def _one(
    session: AsyncSession, conv: Conversation, user: User
) -> ConversationOut:
    return (await _outs(session, [conv], user))[0]


def _owner_of_group(conv: Conversation, membership: ConversationMember) -> None:
    if conv.kind != "group":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only groups are managed by their members",
        )
    if membership.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the group's owner can do this",
        )


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------


@router.get(
    "/",
    response_model=Page[ConversationOut],
    summary="My conversations, latest activity first",
)
async def list_conversations(
    kind: Literal["direct", "group", "event", "role"] | None = None,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if await chat.sync_user(session, current_user.id):
        await session.commit()
    stmt = (
        select(Conversation)
        .join(ConversationMember, ConversationMember.conversation_id == Conversation.id)
        .where(ConversationMember.user_id == current_user.id)
        .order_by(
            func.coalesce(Conversation.last_message_at, Conversation.created_at).desc(),
            Conversation.id.desc(),
        )
    )
    if kind:
        stmt = stmt.where(Conversation.kind == kind)
    page = await paginate(session, stmt, limit, offset)
    page["items"] = await _outs(session, page["items"], current_user)
    return page


@router.get("/{conv_id}", response_model=ConversationOut, summary="One conversation")
async def get_conversation(
    conv_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, _ = await conversation_for(session, conv_id, current_user)
    return await _one(session, conv, current_user)


@router.post(
    "/direct",
    response_model=ConversationOut,
    summary="The DM with someone, created if needed",
)
async def open_direct(
    body: DirectIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if body.user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="That's you"
        )
    if await session.get(User, body.user_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    key = chat.direct_key(current_user.id, body.user_id)
    find = select(Conversation).where(Conversation.direct_key == key)
    conv = (await session.execute(find)).scalar_one_or_none()
    if conv is None:
        conv = Conversation(
            kind="direct", direct_key=key, created_by=current_user.id, created_at=_now()
        )
        session.add(conv)
        try:
            await session.flush()
            session.add_all(
                ConversationMember(conversation_id=conv.id, user_id=u, joined_at=_now())
                for u in (current_user.id, body.user_id)
            )
            await session.commit()
        except IntegrityError:
            # Both opened it at once: the database kept one.
            await session.rollback()
            conv = (await session.execute(find)).scalar_one()
    elif await session.get(ConversationMember, (conv.id, current_user.id)) is None:
        # The pair's key names the caller, so they belong in it.
        session.add(
            ConversationMember(
                conversation_id=conv.id, user_id=current_user.id, joined_at=_now()
            )
        )
        await session.commit()
    return await _one(session, conv, current_user)


@router.post(
    "/group",
    response_model=ConversationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Start a group; I am its owner",
)
async def create_group(
    body: GroupIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    others = set(body.member_ids) - {current_user.id}
    found = set(
        (await session.execute(select(User.id).where(User.id.in_(others)))).scalars()
    )
    if others - found:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unknown member(s)",
        )
    now = _now()
    conv = Conversation(
        kind="group",
        title=body.title.strip(),
        created_by=current_user.id,
        created_at=now,
    )
    session.add(conv)
    await session.flush()
    session.add(
        ConversationMember(
            conversation_id=conv.id,
            user_id=current_user.id,
            role="owner",
            joined_at=now,
        )
    )
    session.add_all(
        ConversationMember(conversation_id=conv.id, user_id=u, joined_at=now)
        for u in sorted(others)
    )
    await session.commit()
    log.info("User %d created group %d", current_user.id, conv.id)
    await chat.tell_members(
        session, conv.id, "conversation.updated", {"conversation_id": conv.id}
    )
    return await _one(session, conv, current_user)


@router.put(
    "/{conv_id}", response_model=ConversationOut, summary="Rename a group (its owner)"
)
async def rename(
    conv_id: int,
    body: RenameIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, membership = await conversation_for(session, conv_id, current_user)
    _owner_of_group(conv, membership)
    conv.title = body.title.strip()
    await session.commit()
    await chat.tell_members(
        session, conv.id, "conversation.updated", {"conversation_id": conv.id}
    )
    return await _one(session, conv, current_user)


@router.get(
    "/{conv_id}/members",
    response_model=Page[ConversationMemberOut],
    summary="Who is in it",
)
async def list_members(
    conv_id: int,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, _ = await conversation_for(session, conv_id, current_user)
    stmt = (
        select(ConversationMember)
        .join(User, User.id == ConversationMember.user_id)
        .where(ConversationMember.conversation_id == conv.id)
        .order_by(User.firstname, User.name, User.id)
    )

    def out(m: ConversationMember) -> ConversationMemberOut:
        u = m.user
        return ConversationMemberOut(
            id=u.id,
            firstname=u.firstname,
            name=u.name,
            username=u.username,
            role=m.role,
            joined_at=m.joined_at,
        )

    return await paginate(session, stmt, limit, offset, out)


@router.post(
    "/{conv_id}/members/{user_id}",
    response_model=ConversationOut,
    summary="Add someone to a group (its owner)",
)
async def add_member(
    conv_id: int,
    user_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, membership = await conversation_for(session, conv_id, current_user)
    _owner_of_group(conv, membership)
    if await session.get(User, user_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    if await session.get(ConversationMember, (conv.id, user_id)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Already a member"
        )
    session.add(
        ConversationMember(conversation_id=conv.id, user_id=user_id, joined_at=_now())
    )
    await session.commit()
    await chat.tell_members(
        session, conv.id, "conversation.updated", {"conversation_id": conv.id}
    )
    return await _one(session, conv, current_user)


@router.delete(
    "/{conv_id}/members/{user_id}",
    response_model=ConversationOut,
    summary="Remove someone from a group (its owner)",
)
async def remove_member(
    conv_id: int,
    user_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, membership = await conversation_for(session, conv_id, current_user)
    _owner_of_group(conv, membership)
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Leave the group instead",
        )
    row = await session.get(ConversationMember, (conv.id, user_id))
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Not a member"
        )
    await session.delete(row)
    await session.commit()
    await chat.tell_members(
        session,
        conv.id,
        "conversation.updated",
        {"conversation_id": conv.id},
        extra=[user_id],
    )
    return await _one(session, conv, current_user)


@router.post(
    "/{conv_id}/leave", status_code=status.HTTP_204_NO_CONTENT, summary="Leave a group"
)
async def leave(
    conv_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, membership = await conversation_for(session, conv_id, current_user)
    if conv.kind != "group":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Only groups can be left"
        )
    emptied = False
    if membership.role == "owner":
        emptied = (
            await chat.promote_successor(session, conv.id, current_user.id) is None
        )
    await session.delete(membership)
    if emptied:
        await chat.delete_conversation(session, [conv.id])
    await session.commit()
    if not emptied:
        await chat.tell_members(
            session,
            conv.id,
            "conversation.updated",
            {"conversation_id": conv.id},
            extra=[current_user.id],
        )


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


@router.get(
    "/{conv_id}/messages",
    response_model=MessagePage,
    summary="History, oldest first; older pages with before_id",
)
async def history(
    conv_id: int,
    before_id: int | None = Query(
        None, description="Only messages older than this one"
    ),
    limit: int = Query(50, ge=1, le=100),
    include_deleted: bool = Query(
        False, description="Admins, outside DMs: show deleted content"
    ),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, _ = await conversation_for(session, conv_id, current_user)
    stmt = select(Message).where(Message.conversation_id == conv.id)
    if before_id is not None:
        stmt = stmt.where(Message.id < before_id)
    rows = list(
        (
            await session.execute(stmt.order_by(Message.id.desc()).limit(limit + 1))
        ).scalars()
    )
    show = include_deleted and chat.sees_deleted(conv, current_user)
    return MessagePage(
        items=[message_out(m, show) for m in reversed(rows[:limit])],
        has_more=len(rows) > limit,
    )


@router.post(
    "/{conv_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
    summary="Send a message",
)
async def send(
    conv_id: int,
    body: MessageIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, membership = await conversation_for(session, conv_id, current_user)
    if conv.archived_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This conversation is archived"
        )
    if not await chat.can_post(session, conv, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only announcements here"
        )
    now = _now()
    message = Message(
        conversation_id=conv.id,
        sender_id=current_user.id,
        body=body.body,
        created_at=now,
    )
    session.add(message)
    conv.last_message_at = now
    await session.flush()
    # Your own message is read.
    membership.last_read_message_id = message.id
    await session.commit()
    await session.refresh(message, ["sender"])
    await chat.tell_members(
        session,
        conv.id,
        "message.created",
        {"conversation_id": conv.id, "message_id": message.id},
    )
    return message_out(message)


@router.post(
    "/{conv_id}/read",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Mark read up to a message",
)
async def mark_read(
    conv_id: int,
    body: ReadIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    conv, membership = await conversation_for(session, conv_id, current_user)
    message = await session.get(Message, body.message_id)
    if message is None or message.conversation_id != conv.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Message not found"
        )
    if (membership.last_read_message_id or 0) < message.id:  # never moves back
        membership.last_read_message_id = message.id
        await session.commit()
        await chat.publish(
            chat.user_channel(current_user.id),
            "conversation.updated",
            {"conversation_id": conv.id},
        )
