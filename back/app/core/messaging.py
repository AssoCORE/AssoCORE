"""Messaging (F6): conversations, who is in them, who may post, purges, export
and erasure. The routes are in `routes/conversations.py` and `routes/messages.py`.

Four kinds:
- `direct`: two people, at most one conversation per pair (`direct_key`).
- `group`: members chosen by the owner.
- `event`: the event's registrants and staff, and admins. Event staff and admins
  post. Archived (read-only) `EVENT_CHAT_ARCHIVE_DAYS` after the event ends, or
  when the event is deleted.
- `role`: one channel per role, for its holders and admins. Admins post.

For event chats and role channels, `conversation_members` rows follow
eligibility. The event routes sync them in their own transaction, a role change
through `on_roles_changed`, and `check_membership()` re-checks the person asking
on every request, so access always matches what they hold now. A periodic
reconcile repairs the rest (new accounts get `member` without a role change).
"""

import logging
import os
import posixpath
import unicodedata
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.notifications import mark_notification_read, upsert_notification
from app.core.realtime import online, publish, user_channel
from app.core.roles import ROLE_ADMIN, RoleChange, label_of, on_roles_changed
from app.core.settings import load_settings
from app.core.worker import claim, fail, poller, utcnow
from app.db.models import (
    Conversation,
    ConversationMember,
    ConversationNotification,
    Event,
    Message,
    MessageAttachment,
    MessageFanout,
    MessageRevision,
    Role,
    User,
    event_registrations,
    event_staff,
    user_roles,
)

log = logging.getLogger(__name__)

EVENT_CHAT_ARCHIVE_DAYS = int(os.getenv("EVENT_CHAT_ARCHIVE_DAYS", "7"))
BODY_MAX_CHARS = 4000
SYNCED = ("event", "role")

ATTACHMENT_MAX_BYTES = int(
    os.getenv("CHAT_ATTACHMENT_MAX_BYTES", str(20 * 1024 * 1024))
)
ATTACHMENTS_PER_MESSAGE = 10
# Unsent uploads one person may hold at once.
MAX_DRAFT_ATTACHMENTS = 20
DRAFT_LIFETIME = timedelta(hours=24)
FOLDER = f"{app_files.ROOT}/Conversations"
# Above this many members, offline notifications go through `message_fanouts`.
FANOUT_INLINE_MAX = 50
# Shown inline; anything else, SVG and HTML included, downloads as a file.
INLINE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
# Re-encoded to WebP on upload, which drops EXIF; GIFs stay as they are (animation).
REENCODED_TYPES = ("image/png", "image/jpeg", "image/webp")


def direct_key(a: int, b: int) -> str:
    return f"{min(a, b)}:{max(a, b)}"


def is_admin(user) -> bool:
    return any(r.name == ROLE_ADMIN for r in user.roles)


async def _admin_ids(session: AsyncSession) -> set[int]:
    return set(
        (
            await session.execute(
                select(user_roles.c.user_id)
                .join(Role, Role.id == user_roles.c.role_id)
                .where(Role.name == ROLE_ADMIN)
            )
        ).scalars()
    )


# ---------------------------------------------------------------------------
# Who belongs where
# ---------------------------------------------------------------------------


async def expected_members(
    session: AsyncSession, conv: Conversation
) -> set[int] | None:
    """Who should be in a synced conversation, or None when its rows are the
    truth (DMs, groups, and event chats whose event was deleted)."""
    if conv.kind == "role" and conv.role_id is not None:
        holders = select(user_roles.c.user_id).where(
            user_roles.c.role_id == conv.role_id
        )
    elif conv.kind == "event" and conv.event_id is not None:
        holders = (
            select(event_registrations.c.user_id)
            .where(event_registrations.c.event_id == conv.event_id)
            .union(
                select(event_staff.c.user_id).where(
                    event_staff.c.event_id == conv.event_id
                )
            )
        )
    else:
        return None
    return set((await session.execute(holders)).scalars()) | await _admin_ids(session)


async def reconcile(session: AsyncSession, conv: Conversation) -> set[int]:
    """Bring a synced conversation's rows in line, without committing. Returns
    the users added or removed."""
    expected = await expected_members(session, conv)
    if expected is None:
        return set()
    current = set(
        (
            await session.execute(
                select(ConversationMember.user_id).where(
                    ConversationMember.conversation_id == conv.id
                )
            )
        ).scalars()
    )
    added, removed = expected - current, current - expected
    session.add_all(
        ConversationMember(conversation_id=conv.id, user_id=u) for u in added
    )
    if removed:
        await session.execute(
            delete(ConversationMember).where(
                ConversationMember.conversation_id == conv.id,
                ConversationMember.user_id.in_(removed),
            )
        )
    return added | removed


async def _is_admin_id(session: AsyncSession, user_id: int) -> bool:
    return bool(
        await session.scalar(
            select(func.count())
            .select_from(user_roles)
            .join(Role, Role.id == user_roles.c.role_id)
            .where(user_roles.c.user_id == user_id, Role.name == ROLE_ADMIN)
        )
    )


async def is_eligible(
    session: AsyncSession, conv: Conversation, user_id: int
) -> bool | None:
    """Whether one person belongs in a synced conversation, or None when its
    rows are the truth."""
    if conv.kind == "role" and conv.role_id is not None:
        tables = [(user_roles, user_roles.c.role_id, conv.role_id)]
    elif conv.kind == "event" and conv.event_id is not None:
        tables = [
            (event_registrations, event_registrations.c.event_id, conv.event_id),
            (event_staff, event_staff.c.event_id, conv.event_id),
        ]
    else:
        return None
    for table, key, value in tables:
        if await session.scalar(
            select(func.count())
            .select_from(table)
            .where(key == value, table.c.user_id == user_id)
        ):
            return True
    return await _is_admin_id(session, user_id)


async def sync_member(session: AsyncSession, conv: Conversation, user_id: int) -> bool:
    """Add or remove one person from a synced conversation, without committing.
    Returns whether anything changed."""
    eligible = await is_eligible(session, conv, user_id)
    if eligible is None:
        return False
    row = await session.get(ConversationMember, (conv.id, user_id))
    if eligible and row is None:
        session.add(ConversationMember(conversation_id=conv.id, user_id=user_id))
        return True
    if not eligible and row is not None:
        await session.delete(row)
        return True
    return False


async def event_chat(session: AsyncSession, event_id: int) -> Conversation | None:
    return (
        await session.execute(
            select(Conversation).where(Conversation.event_id == event_id)
        )
    ).scalar_one_or_none()


async def ensure_event_chat(session: AsyncSession, event) -> Conversation:
    """The event's chat, created if missing, without committing."""
    conv = await event_chat(session, event.id)
    if conv is None:
        conv = Conversation(
            kind="event",
            title=event.title,
            event_id=event.id,
            created_by=event.creator_id,
        )
        session.add(conv)
        await session.flush()
    return conv


async def sync_event_member(session: AsyncSession, event_id: int, user_id: int) -> None:
    """After a registration or staff change, in the same transaction."""
    conv = await event_chat(session, event_id)
    if conv is not None and conv.archived_at is None:
        await sync_member(session, conv, user_id)


async def archive_event_chat(
    session: AsyncSession, event_id: int
) -> Conversation | None:
    """The event is being deleted: keep its chat, read-only, without committing."""
    conv = await event_chat(session, event_id)
    if conv is not None:
        conv.event_id = None
        conv.archived_at = conv.archived_at or utcnow()
    return conv


async def ensure_role_channels(session: AsyncSession) -> list[Conversation]:
    """One channel per role, created if missing, without committing."""
    roles = list((await session.execute(select(Role))).scalars())
    have = {
        c.role_id: c
        for c in (
            await session.execute(
                select(Conversation).where(Conversation.kind == "role")
            )
        ).scalars()
    }
    for role in roles:
        if role.id not in have:
            conv = Conversation(kind="role", title=label_of(role.name), role_id=role.id)
            session.add(conv)
            have[role.id] = conv
    await session.flush()
    return list(have.values())


async def sync_user(session: AsyncSession, user_id: int) -> set[int]:
    """Bring one person's event chat and role channel rows in line, without
    committing. Returns the conversations that changed."""
    live = (Conversation.kind.in_(SYNCED), Conversation.archived_at.is_(None))
    if await _is_admin_id(session, user_id):
        expected = select(Conversation.id).where(
            *live,
            or_(Conversation.role_id.is_not(None), Conversation.event_id.is_not(None)),
        )
    else:
        roles = select(user_roles.c.role_id).where(user_roles.c.user_id == user_id)
        events = (
            select(event_registrations.c.event_id)
            .where(event_registrations.c.user_id == user_id)
            .union(
                select(event_staff.c.event_id).where(event_staff.c.user_id == user_id)
            )
        )
        expected = select(Conversation.id).where(
            *live,
            or_(Conversation.role_id.in_(roles), Conversation.event_id.in_(events)),
        )
    want = set((await session.execute(expected)).scalars())
    have = set(
        (
            await session.execute(
                select(ConversationMember.conversation_id)
                .join(
                    Conversation, Conversation.id == ConversationMember.conversation_id
                )
                .where(ConversationMember.user_id == user_id, *live)
            )
        ).scalars()
    )
    session.add_all(
        ConversationMember(conversation_id=c, user_id=user_id) for c in want - have
    )
    if have - want:
        await session.execute(
            delete(ConversationMember).where(
                ConversationMember.user_id == user_id,
                ConversationMember.conversation_id.in_(have - want),
            )
        )
    return want ^ have


@on_roles_changed
async def _follow_role_change(session: AsyncSession, change: RoleChange) -> None:
    changed = await sync_user(session, change.user_id)
    await session.commit()
    for conv_id in changed:
        await publish(
            user_channel(change.user_id),
            "conversation.updated",
            {"conversation_id": conv_id},
        )


# ---------------------------------------------------------------------------
# Access and rights
# ---------------------------------------------------------------------------


async def check_membership(
    session: AsyncSession, conv: Conversation, user
) -> ConversationMember | None:
    """The caller's membership, after re-checking eligibility for synced
    conversations (committing any change). None means: answer 404."""
    if conv.kind in SYNCED and conv.archived_at is None:
        if await sync_member(session, conv, user.id):
            await session.commit()
    return await session.get(ConversationMember, (conv.id, user.id))


async def can_post(session: AsyncSession, conv: Conversation, user) -> bool:
    if conv.archived_at is not None:
        return False
    if conv.kind in ("direct", "group"):
        return True
    if is_admin(user):
        return True
    if conv.kind == "event" and conv.event_id is not None:
        return bool(
            await session.scalar(
                select(func.count()).where(
                    event_staff.c.event_id == conv.event_id,
                    event_staff.c.user_id == user.id,
                )
            )
        )
    return False


def sees_deleted(conv: Conversation, user) -> bool:
    """Admins read deleted content, outside DMs only."""
    return conv.kind != "direct" and is_admin(user)


async def member_ids(session: AsyncSession, conv_id: int) -> list[int]:
    return list(
        (
            await session.execute(
                select(ConversationMember.user_id).where(
                    ConversationMember.conversation_id == conv_id
                )
            )
        ).scalars()
    )


async def tell_members(
    session: AsyncSession,
    conv_id: int,
    event: str,
    payload: dict,
    extra: list[int] = (),
) -> None:
    """An invalidation hint to every member's own channel, after the commit."""
    for uid in dict.fromkeys([*await member_ids(session, conv_id), *extra]):
        await publish(user_channel(uid), event, payload)


async def delete_conversation(session: AsyncSession, conv_ids: list[int]) -> list[str]:
    """Delete conversations with their messages and attachments, without
    committing. Explicit, as SQLite ignores ON DELETE. Returns the attachment
    folders to remove once committed (`remove_files()`)."""
    if not conv_ids:
        return []
    with_files = set(
        (
            await session.execute(
                select(MessageAttachment.conversation_id).where(
                    MessageAttachment.conversation_id.in_(conv_ids)
                )
            )
        ).scalars()
    )
    messages = select(Message.id).where(Message.conversation_id.in_(conv_ids))
    await session.execute(
        delete(MessageRevision).where(MessageRevision.message_id.in_(messages))
    )
    await session.execute(
        delete(MessageFanout).where(MessageFanout.message_id.in_(messages))
    )
    await session.execute(
        delete(MessageAttachment).where(MessageAttachment.conversation_id.in_(conv_ids))
    )
    await session.execute(
        delete(ConversationNotification).where(
            ConversationNotification.conversation_id.in_(conv_ids)
        )
    )
    await session.execute(delete(Message).where(Message.conversation_id.in_(conv_ids)))
    await session.execute(
        delete(ConversationMember).where(
            ConversationMember.conversation_id.in_(conv_ids)
        )
    )
    await session.execute(delete(Conversation).where(Conversation.id.in_(conv_ids)))
    return [folder_of(c) for c in sorted(with_files)]


async def promote_successor(
    session: AsyncSession, conv_id: int, leaving: int
) -> int | None:
    """The longest-standing other member becomes owner. Returns them, or None
    when nobody is left."""
    successor = (
        await session.execute(
            select(ConversationMember)
            .where(
                ConversationMember.conversation_id == conv_id,
                ConversationMember.user_id != leaving,
            )
            .order_by(ConversationMember.joined_at, ConversationMember.user_id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if successor is None:
        return None
    successor.role = "owner"
    return successor.user_id


# ---------------------------------------------------------------------------
# Attachments
# ---------------------------------------------------------------------------


def sniff(data: bytes) -> str:
    """The content type, from the bytes alone. Only types we can recognise for
    sure are named; everything else is a plain download."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    return "application/octet-stream"


def clean_filename(name: str | None) -> str:
    """A display name: no path, no control characters, at most 255 characters."""
    base = posixpath.basename((name or "").replace("\\", "/"))
    base = "".join(c for c in base if unicodedata.category(c)[0] != "C").strip()
    return (base or "file")[:255]


def folder_of(conv_id: int) -> str:
    return f"{FOLDER}/{conv_id}"


async def remove_files(paths: list[str]) -> None:
    """Best-effort, after the commit: the daily reconcile removes what fails."""
    for path in paths:
        try:
            await app_files.remove(path)
        except Exception:
            log.warning("Could not remove a chat attachment file", exc_info=True)


async def drop_attachments(session: AsyncSession, *where) -> list[str]:
    """Delete attachment rows, without committing. Returns their files, to
    remove once committed."""
    rows = (
        await session.execute(
            select(MessageAttachment.id, MessageAttachment.nc_path).where(*where)
        )
    ).all()
    if rows:
        await session.execute(
            delete(MessageAttachment).where(
                MessageAttachment.id.in_([r.id for r in rows])
            )
        )
    return [r.nc_path for r in rows]


async def _drop_messages(session: AsyncSession, ids: list[int]) -> list[str]:
    await session.execute(
        delete(MessageRevision).where(MessageRevision.message_id.in_(ids))
    )
    await session.execute(
        delete(MessageFanout).where(MessageFanout.message_id.in_(ids))
    )
    paths = await drop_attachments(session, MessageAttachment.message_id.in_(ids))
    await session.execute(delete(Message).where(Message.id.in_(ids)))
    return paths


# ---------------------------------------------------------------------------
# Offline notifications
# ---------------------------------------------------------------------------


def _plural(n: int) -> str:
    return f"{n} new message" if n == 1 else f"{n} new messages"


async def notify_offline(session: AsyncSession, message_id: int) -> int:
    """One notification per conversation for every member without an open
    stream, rewritten as messages arrive ("3 new messages from Marie"). Runs
    after the message's commit. Returns how many were written."""
    message = await session.get(Message, message_id)
    if message is None or message.deleted_at is not None:
        return 0
    conv = await session.get(Conversation, message.conversation_id)
    members = {
        m.user_id: m
        for m in (
            await session.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == conv.id,
                    ConversationMember.user_id != message.sender_id,
                )
            )
        ).scalars()
    }
    away = set(members) - await online(list(members))
    sender = message.sender
    sent = 0
    for user_id in sorted(away):
        unread = await session.scalar(
            select(func.count()).where(
                Message.conversation_id == conv.id,
                Message.id > (members[user_id].last_read_message_id or 0),
                or_(Message.sender_id.is_(None), Message.sender_id != user_id),
                Message.deleted_at.is_(None),
            )
        )
        if not unread:
            continue
        if conv.kind == "direct":
            text = f"{_plural(unread)} from {sender.firstname if sender else 'a deleted user'}"
        else:
            text = f"{_plural(unread)} in {conv.title}"
        record = await session.get(ConversationNotification, (conv.id, user_id))
        replaces = record.notification_id if record else None

        async def remember(
            notification_id: int, user_id=user_id, record=record
        ) -> None:
            if record is not None:
                record.notification_id = notification_id
            else:
                session.add(
                    ConversationNotification(
                        conversation_id=conv.id,
                        user_id=user_id,
                        notification_id=notification_id,
                    )
                )

        if await upsert_notification(
            session,
            user_id,
            text,
            replaces=replaces,
            link=f"/messages?conversation={conv.id}",
            from_id=message.sender_id,
            on_created=remember,
        ):
            sent += 1
    return sent


async def after_send(session: AsyncSession, message_id: int, members: int) -> None:
    """Offline notifications for a new message, after its commit: in the
    request for small conversations, through the worker above
    `FANOUT_INLINE_MAX` members."""
    if members > FANOUT_INLINE_MAX:
        session.add(MessageFanout(message_id=message_id))
        await session.commit()
    else:
        await notify_offline(session, message_id)


async def read_up_to_end(session: AsyncSession, conv_id: int, user_id: int) -> None:
    """The member has read everything: their notification for it is read too."""
    record = await session.get(ConversationNotification, (conv_id, user_id))
    if record is not None:
        await mark_notification_read(session, user_id, record.notification_id)


# ---------------------------------------------------------------------------
# Background jobs
# ---------------------------------------------------------------------------


async def reconcile_all(session: AsyncSession) -> int:
    """Role channels and event chats exist and hold the right people."""
    await ensure_role_channels(session)
    without_chat = (
        await session.execute(
            select(Event).where(
                ~select(Conversation.id)
                .where(Conversation.event_id == Event.id)
                .exists()
            )
        )
    ).scalars()
    for event in without_chat:
        await ensure_event_chat(session, event)
    changed = 0
    convs = (
        await session.execute(
            select(Conversation).where(
                Conversation.kind.in_(SYNCED), Conversation.archived_at.is_(None)
            )
        )
    ).scalars()
    for conv in list(convs):
        changed += len(await reconcile(session, conv))
    await session.commit()
    return changed


async def archive_ended_event_chats(
    session: AsyncSession, now: datetime | None = None
) -> int:
    cutoff = (now or utcnow()) - timedelta(days=EVENT_CHAT_ARCHIVE_DAYS)
    ended = select(Event.id).where(Event.end_date < cutoff)
    result = await session.execute(
        update(Conversation)
        .where(
            Conversation.kind == "event",
            Conversation.archived_at.is_(None),
            Conversation.event_id.in_(ended),
        )
        .values(archived_at=now or utcnow())
    )
    await session.commit()
    return result.rowcount or 0


async def purge_archived_chats(
    session: AsyncSession, months: int, now: datetime | None = None, batch: int = 20
) -> int:
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    ids = list(
        (
            await session.execute(
                select(Conversation.id)
                .where(Conversation.kind == "event", Conversation.archived_at < cutoff)
                .limit(batch)
            )
        ).scalars()
    )
    folders = await delete_conversation(session, ids)
    await session.commit()
    await remove_files(folders)
    return len(ids)


async def purge_old_messages(
    session: AsyncSession, months: int, now: datetime | None = None, batch: int = 500
) -> int:
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    ids = list(
        (
            await session.execute(
                select(Message.id).where(Message.created_at < cutoff).limit(batch)
            )
        ).scalars()
    )
    paths = await _drop_messages(session, ids) if ids else []
    await session.commit()
    await remove_files(paths)
    return len(ids)


async def purge_deleted_messages(
    session: AsyncSession, days: int, now: datetime | None = None
) -> int:
    """Erase the content of messages deleted more than `days` ago; "message
    supprimé" stays."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    ids = list(
        (
            await session.execute(
                select(Message.id).where(
                    Message.deleted_at < cutoff,
                    or_(
                        Message.body.is_not(None),
                        select(MessageAttachment.id)
                        .where(MessageAttachment.message_id == Message.id)
                        .exists(),
                    ),
                )
            )
        ).scalars()
    )
    paths = []
    if ids:
        await session.execute(
            delete(MessageRevision).where(MessageRevision.message_id.in_(ids))
        )
        paths = await drop_attachments(session, MessageAttachment.message_id.in_(ids))
        await session.execute(
            update(Message).where(Message.id.in_(ids)).values(body=None)
        )
    await session.commit()
    await remove_files(paths)
    return len(ids)


async def sweep_draft_attachments(
    session: AsyncSession, now: datetime | None = None
) -> int:
    """Uploads never sent, after `DRAFT_LIFETIME`."""
    paths = await drop_attachments(
        session,
        MessageAttachment.message_id.is_(None),
        MessageAttachment.created_at < (now or utcnow()) - DRAFT_LIFETIME,
    )
    await session.commit()
    await remove_files(paths)
    return len(paths)


async def reconcile_files(session: AsyncSession) -> int:
    """Remove files no row references: deletes that failed, the folders of
    deleted conversations, and the attachments of erased accounts. Returns 0
    (one pass a day is enough)."""
    stray = []
    for folder in await app_files.folders(FOLDER):
        name = posixpath.basename(folder)
        if not name.isdigit() or await session.get(Conversation, int(name)) is None:
            stray.append(folder)
            continue
        known = set(
            (
                await session.execute(
                    select(MessageAttachment.nc_path).where(
                        MessageAttachment.conversation_id == int(name)
                    )
                )
            ).scalars()
        )
        stray += await app_files.orphans(folder, known, DRAFT_LIFETIME)
    await remove_files(stray)
    return 0


async def run_fanouts(session: AsyncSession) -> int:
    rows = await claim(session, MessageFanout, batch=5)
    for row_id, message_id in [(r.id, r.message_id) for r in rows]:
        try:
            await notify_offline(session, message_id)
            await session.execute(
                delete(MessageFanout).where(MessageFanout.id == row_id)
            )
            await session.commit()
        except Exception as error:
            await session.rollback()
            row = await session.get(MessageFanout, row_id)
            if row is not None:
                await fail(session, row, error)
    return len(rows)


@poller("reconcile_conversations", every=timedelta(hours=1))
async def _reconcile_hourly(session: AsyncSession) -> int:
    return await reconcile_all(session)


@poller("message_fanouts")
async def _fanouts(session: AsyncSession) -> int:
    return await run_fanouts(session)


@poller("sweep_chat_draft_attachments", every=timedelta(hours=1))
async def _sweep_drafts(session: AsyncSession) -> int:
    return await sweep_draft_attachments(session)


@poller("reconcile_chat_files", every=timedelta(days=1))
async def _reconcile_files_daily(session: AsyncSession) -> int:
    return await reconcile_files(session)


@poller("archive_event_chats", every=timedelta(hours=1))
async def _archive_hourly(session: AsyncSession) -> int:
    return await archive_ended_event_chats(session)


@poller("purge_archived_chats", every=timedelta(days=1))
async def _purge_archived_daily(session: AsyncSession) -> int:
    return await purge_archived_chats(
        session, (await load_settings(session)).archived_chat_retention_months
    )


@poller("purge_old_messages", every=timedelta(days=1))
async def _purge_old_daily(session: AsyncSession) -> int:
    return await purge_old_messages(
        session, (await load_settings(session)).message_retention_months
    )


@poller("purge_deleted_messages", every=timedelta(days=1))
async def _purge_deleted_daily(session: AsyncSession) -> int:
    return await purge_deleted_messages(
        session, (await load_settings(session)).deleted_content_retention_days
    )


# ---------------------------------------------------------------------------
# Export and erasure (GDPR art. 15, 17, 20)
# ---------------------------------------------------------------------------


@export_section("messaging")
async def _export_messaging(session: AsyncSession, user) -> dict:
    """The user's conversations (metadata) and their own messages, never others'."""
    convs = (
        await session.execute(
            select(Conversation, ConversationMember)
            .join(
                ConversationMember,
                ConversationMember.conversation_id == Conversation.id,
            )
            .where(ConversationMember.user_id == user.id)
            .order_by(Conversation.id)
        )
    ).all()
    messages = list(
        (
            await session.execute(
                select(Message)
                .where(Message.sender_id == user.id)
                .order_by(Message.created_at, Message.id)
            )
        ).scalars()
    )
    revisions: dict[int, list[dict]] = {}
    if messages:
        for r in (
            await session.execute(
                select(MessageRevision)
                .where(MessageRevision.message_id.in_([m.id for m in messages]))
                .order_by(MessageRevision.created_at, MessageRevision.id)
            )
        ).scalars():
            revisions.setdefault(r.message_id, []).append(
                {"body": r.body, "created_at": r.created_at.isoformat()}
            )

    def iso(d):
        return d.isoformat() if d else None

    return {
        "conversations": [
            {
                "id": c.id,
                "kind": c.kind,
                "title": c.title,
                "role": m.role,
                "joined_at": iso(m.joined_at),
            }
            for c, m in convs
        ],
        "messages": [
            {
                "conversation_id": m.conversation_id,
                "body": m.body,
                "created_at": iso(m.created_at),
                "edited_at": iso(m.edited_at),
                "deleted_at": iso(m.deleted_at),
                "revisions": revisions.get(m.id, []),
                # The files themselves: GET /attachment/{id}, while the message isn't deleted.
                "attachments": [
                    {
                        "id": a.id,
                        "filename": a.filename,
                        "content_type": a.content_type,
                        "size": a.size,
                        "created_at": iso(a.created_at),
                    }
                    for a in m.attachments
                ],
            }
            for m in messages
        ],
    }


@erasure_step("messaging")
async def _erase_messaging(session: AsyncSession, user) -> None:
    """The user's messages lose their content at once and show "message
    supprimé" from "Utilisateur supprimé". They leave every conversation: groups
    they owned pass to the longest-standing member, empty groups go. DMs stay for
    the other person, read-only."""
    mine = select(Message.id).where(Message.sender_id == user.id)
    await session.execute(
        delete(MessageRevision).where(MessageRevision.message_id.in_(mine))
    )
    # Rows now; the files go with the daily `reconcile_chat_files`.
    await drop_attachments(
        session,
        or_(
            MessageAttachment.message_id.in_(mine),
            MessageAttachment.uploaded_by == user.id,
        ),
    )
    await session.execute(
        delete(ConversationNotification).where(
            ConversationNotification.user_id == user.id
        )
    )
    now = utcnow()
    await session.execute(
        update(Message)
        .where(Message.sender_id == user.id)
        .values(
            body=None, sender_id=None, deleted_at=func.coalesce(Message.deleted_at, now)
        )
    )
    await session.execute(
        update(Message).where(Message.deleted_by == user.id).values(deleted_by=None)
    )
    await session.execute(
        update(Conversation)
        .where(Conversation.created_by == user.id)
        .values(created_by=None)
    )

    owned = (
        (
            await session.execute(
                select(ConversationMember.conversation_id)
                .join(
                    Conversation, Conversation.id == ConversationMember.conversation_id
                )
                .where(
                    ConversationMember.user_id == user.id,
                    ConversationMember.role == "owner",
                    Conversation.kind == "group",
                )
            )
        )
        .scalars()
        .all()
    )
    empty = []
    for conv_id in owned:
        if await promote_successor(session, conv_id, user.id) is None:
            empty.append(conv_id)
    # A DM keeps its history for the other person, but no one is left to read
    # a new message: it becomes read-only.
    await session.execute(
        update(Conversation)
        .where(
            Conversation.kind == "direct",
            Conversation.archived_at.is_(None),
            Conversation.id.in_(
                select(ConversationMember.conversation_id).where(
                    ConversationMember.user_id == user.id
                )
            ),
        )
        .values(archived_at=now)
    )
    await session.execute(
        delete(ConversationMember).where(ConversationMember.user_id == user.id)
    )
    await delete_conversation(session, empty)
