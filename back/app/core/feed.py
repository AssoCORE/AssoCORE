"""The activity feed (F9): who reads what, automatic entries, deleting, purges,
export and erasure. The routes are in `routes/feed.py`.

Other features add their automatic entries through here: events now
(`add_event_entry()`), polls (F8) and sent newsletters (F5) later, with
`delete_posts()` when their object goes.

Real time: a post's events go to the topic of its audience, `feed:all` or
`feed:<role name>` per audience role (plus `feed:admin`, since admins read
everything), and to its author. Clients follow `feed:all` and one topic per
role they hold, and refetch over REST.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, exists, false, func, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.core import app_files
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.realtime import publish, topic, user_channel
from app.core.roles import FEED_MODERATORS, FEED_WRITERS, ROLE_ADMIN
from app.core.settings import load_settings
from app.core.worker import poller, utcnow
from app.db.models import (
    Post,
    PostComment,
    PostCommentRevision,
    PostImage,
    PostNotification,
    PostReaction,
    Role,
    post_audience_roles,
)
from app.schemas.feed import REACTION_GLYPHS, REACTIONS

log = logging.getLogger(__name__)

FEED_FOLDER = f"{app_files.ROOT}/Feed"
DAILY = timedelta(days=1)
# Images uploaded for a post that was never published.
DRAFT_IMAGE_HOURS = 24


def _role_names(user) -> set[str]:
    return {r.name for r in user.roles}


def is_admin(user) -> bool:
    return ROLE_ADMIN in _role_names(user)


def is_writer(user) -> bool:
    return bool(_role_names(user) & set(FEED_WRITERS))


def is_moderator(user) -> bool:
    return bool(_role_names(user) & set(FEED_MODERATORS))


def visible_to(user) -> ColumnElement[bool]:
    """The SQL filter for the posts `user` may read: everything for admins,
    otherwise posts for everyone, posts for a role they hold, and their own."""
    if is_admin(user):
        return true()
    role_ids = [r.id for r in user.roles]
    return or_(
        Post.audience == "all",
        Post.author_id == user.id,
        exists().where(
            post_audience_roles.c.post_id == Post.id,
            post_audience_roles.c.role_id.in_(role_ids) if role_ids else false(),
        ),
    )


def can_read(user, post: Post) -> bool:
    """`visible_to()` for one loaded post (`audience_roles` loaded)."""
    if is_admin(user) or post.audience == "all" or post.author_id == user.id:
        return True
    return bool({r.name for r in post.audience_roles} & _role_names(user))


def can_manage(user, post: Post) -> bool:
    """Edit or delete: the author while they can still write, or a moderator."""
    return is_moderator(user) or (post.author_id == user.id and is_writer(user))


def reaction_key(value: str) -> str | None:
    """The stored key for an emoji from the fixed set, given as the glyph (with
    or without its variation selector) or as the key itself."""
    if value in REACTION_GLYPHS:
        return value
    bare = value.replace("️", "")
    for glyph, key in REACTIONS.items():
        if glyph.replace("️", "") == bare:
            return key
    return None


# ---------------------------------------------------------------------------
# Real time
# ---------------------------------------------------------------------------


@topic("feed")
async def _may_follow_feed(session: AsyncSession, user, ident: str) -> bool:
    return ident == "all" or is_admin(user) or ident in _role_names(user)


def channels_of(post: Post) -> list[str]:
    """Where a post's events go. Computed before a delete, while it is loaded."""
    if post.audience == "all":
        found = ["feed:all"]
    else:
        names = {r.name for r in post.audience_roles} | {ROLE_ADMIN}
        found = [f"feed:{n}" for n in sorted(names)]
    if post.author_id is not None:
        found.append(user_channel(post.author_id))
    return found


async def publish_to(channels: list[str], event: str, payload: dict) -> None:
    """Send an invalidation hint after the commit. Never raises."""
    for channel in channels:
        await publish(channel, event, payload)


# ---------------------------------------------------------------------------
# Automatic entries
# ---------------------------------------------------------------------------


def add_event_entry(session: AsyncSession, event) -> Post:
    """The feed entry announcing a new event, in the caller's transaction."""
    post = Post(
        kind="event", event_id=event.id, author_id=event.creator_id, audience="all"
    )
    session.add(post)
    return post


def poll_entry(session: AsyncSession, poll, entry: Post | None = None) -> Post:
    """The feed entry announcing a poll (F8 `announce_in_feed`), created or
    brought in line with the poll's audience, in the caller's transaction. A
    poll no longer announced has its entries removed with `delete_posts()`."""
    if entry is None:
        entry = Post(kind="poll", poll_id=poll.id, author_id=poll.creator_id)
        session.add(entry)
    entry.audience = poll.audience
    entry.audience_roles = list(poll.audience_roles)
    return entry


async def entries_for(session: AsyncSession, **link) -> list[Post]:
    """The automatic entries linked to an object, e.g. `event_id=3`."""
    ((column, value),) = link.items()
    return list(
        (
            await session.execute(select(Post).where(getattr(Post, column) == value))
        ).scalars()
    )


# ---------------------------------------------------------------------------
# Deleting
# ---------------------------------------------------------------------------


async def delete_posts(session: AsyncSession, post_ids: list[int]) -> list[str]:
    """Delete posts with their comments, reactions and images, without
    committing. Returns the image files to remove once committed (`remove_files()`).

    Explicit rather than left to ON DELETE CASCADE, which SQLite (the tests) ignores.
    """
    if not post_ids:
        return []
    paths = list(
        (
            await session.execute(
                select(PostImage.nc_path).where(PostImage.post_id.in_(post_ids))
            )
        ).scalars()
    )
    comments = select(PostComment.id).where(PostComment.post_id.in_(post_ids))
    await session.execute(
        delete(PostCommentRevision).where(PostCommentRevision.comment_id.in_(comments))
    )
    for model in (PostComment, PostReaction, PostImage, PostNotification):
        await session.execute(delete(model).where(model.post_id.in_(post_ids)))
    await session.execute(
        delete(post_audience_roles).where(post_audience_roles.c.post_id.in_(post_ids))
    )
    await session.execute(delete(Post).where(Post.id.in_(post_ids)))
    return paths


async def remove_files(paths: list[str]) -> None:
    """Best-effort: a file left behind is removed by the daily reconcile."""
    for path in paths:
        try:
            await app_files.remove(path)
        except Exception:
            log.warning("Could not delete a feed image file, the reconcile will retry")


# ---------------------------------------------------------------------------
# Retention (GDPR art. 5(1)(e))
# ---------------------------------------------------------------------------


async def purge_posts(
    session: AsyncSession, months: int, now: datetime | None = None, batch: int = 100
) -> int:
    """Delete posts (every kind, pinned too) created more than `months` (30-day
    months) ago, with everything attached. Returns how many."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    ids = list(
        (
            await session.execute(
                select(Post.id).where(Post.created_at < cutoff).limit(batch)
            )
        ).scalars()
    )
    paths = await delete_posts(session, ids)
    await session.commit()
    await remove_files(paths)
    return len(ids)


async def purge_deleted_comments(
    session: AsyncSession, days: int, now: datetime | None = None
) -> int:
    """Erase the content of comments deleted more than `days` ago; the
    "commentaire supprimé" placeholder stays."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    ids = list(
        (
            await session.execute(
                select(PostComment.id).where(
                    PostComment.deleted_at < cutoff, PostComment.body.is_not(None)
                )
            )
        ).scalars()
    )
    if ids:
        await session.execute(
            delete(PostCommentRevision).where(PostCommentRevision.comment_id.in_(ids))
        )
        await session.execute(
            update(PostComment).where(PostComment.id.in_(ids)).values(body=None)
        )
    await session.commit()
    return len(ids)


async def sweep_draft_images(session: AsyncSession, now: datetime | None = None) -> int:
    """Delete images uploaded for a post that was never published."""
    cutoff = (now or utcnow()) - timedelta(hours=DRAFT_IMAGE_HOURS)
    rows = list(
        (
            await session.execute(
                select(PostImage).where(
                    PostImage.post_id.is_(None), PostImage.created_at < cutoff
                )
            )
        ).scalars()
    )
    paths = [r.nc_path for r in rows]
    if rows:
        await session.execute(
            delete(PostImage).where(PostImage.id.in_([r.id for r in rows]))
        )
    await session.commit()
    await remove_files(paths)
    return len(rows)


async def reconcile_files(session: AsyncSession) -> int:
    """Remove files in the feed folder that no image row references: deletes
    that failed, and the drafts of erased accounts."""
    known = set((await session.execute(select(PostImage.nc_path))).scalars())
    try:
        stray = await app_files.orphans(
            FEED_FOLDER, known, older_than=timedelta(hours=1)
        )
    except Exception:
        log.warning("Could not list the feed image folder")
        return 0
    await remove_files(stray)
    return 0  # the files are not rows: don't make the loop run again at once


@poller("purge_feed_posts", every=DAILY)
async def _purge_posts_daily(session: AsyncSession) -> int:
    return await purge_posts(
        session, (await load_settings(session)).feed_post_retention_months
    )


@poller("purge_deleted_feed_comments", every=DAILY)
async def _purge_deleted_comments_daily(session: AsyncSession) -> int:
    days = (await load_settings(session)).deleted_content_retention_days
    return await purge_deleted_comments(session, days)


@poller("sweep_feed_draft_images", every=timedelta(hours=1))
async def _sweep_drafts(session: AsyncSession) -> int:
    return await sweep_draft_images(session)


@poller("reconcile_feed_files", every=DAILY)
async def _reconcile_daily(session: AsyncSession) -> int:
    return await reconcile_files(session)


# ---------------------------------------------------------------------------
# Export and erasure (GDPR art. 15, 17, 20)
# ---------------------------------------------------------------------------


@export_section("feed")
async def _export_feed(session: AsyncSession, user) -> dict:
    """The user's posts, comments (with earlier versions) and reactions."""
    posts = (
        await session.execute(
            select(Post)
            .where(Post.author_id == user.id)
            .order_by(Post.created_at, Post.id)
        )
    ).scalars()
    comments = list(
        (
            await session.execute(
                select(PostComment)
                .where(PostComment.author_id == user.id)
                .order_by(PostComment.created_at, PostComment.id)
            )
        ).scalars()
    )
    revisions: dict[int, list[dict]] = {}
    if comments:
        rows = (
            await session.execute(
                select(PostCommentRevision)
                .where(PostCommentRevision.comment_id.in_([c.id for c in comments]))
                .order_by(PostCommentRevision.created_at, PostCommentRevision.id)
            )
        ).scalars()
        for r in rows:
            revisions.setdefault(r.comment_id, []).append(
                {"body": r.body, "created_at": r.created_at.isoformat()}
            )
    reactions = (
        await session.execute(
            select(PostReaction.post_id, PostReaction.emoji)
            .where(PostReaction.user_id == user.id)
            .order_by(PostReaction.post_id)
        )
    ).all()

    def iso(d):
        return d.isoformat() if d else None

    return {
        "posts": [
            {
                "id": p.id,
                "kind": p.kind,
                "title": p.title,
                "body_md": p.body_md,
                "created_at": iso(p.created_at),
                "edited_at": iso(p.edited_at),
                "images": [i.filename for i in p.images],
            }
            for p in posts
        ],
        "comments": [
            {
                "post_id": c.post_id,
                "body": c.body,
                "created_at": iso(c.created_at),
                "edited_at": iso(c.edited_at),
                "deleted_at": iso(c.deleted_at),
                "revisions": revisions.get(c.id, []),
            }
            for c in comments
        ],
        "reactions": [
            {"post_id": pid, "emoji": REACTION_GLYPHS.get(key, key)}
            for pid, key in reactions
        ],
    }


@erasure_step("feed")
async def _erase_feed(session: AsyncSession, user) -> None:
    """Comments (with their revisions) and reactions go. Posts stay, published
    on behalf of the association, with the author removed (decided). Draft
    images go; their files are removed by the reconcile."""
    mine = select(PostComment.id).where(PostComment.author_id == user.id)
    await session.execute(
        delete(PostCommentRevision).where(PostCommentRevision.comment_id.in_(mine))
    )
    await session.execute(delete(PostComment).where(PostComment.author_id == user.id))
    await session.execute(delete(PostReaction).where(PostReaction.user_id == user.id))
    await session.execute(
        update(Post).where(Post.author_id == user.id).values(author_id=None)
    )
    await session.execute(
        update(PostComment)
        .where(PostComment.deleted_by == user.id)
        .values(deleted_by=None)
    )
    await session.execute(
        delete(PostImage).where(
            PostImage.uploaded_by == user.id, PostImage.post_id.is_(None)
        )
    )
    await session.execute(
        update(PostImage)
        .where(PostImage.uploaded_by == user.id)
        .values(uploaded_by=None)
    )


async def known_roles(
    session: AsyncSession, names: list[str]
) -> tuple[list[Role], set[str]]:
    """The roles named, and the names that match none."""
    roles = list(
        (await session.execute(select(Role).where(Role.name.in_(names)))).scalars()
    )
    return roles, set(names) - {r.name for r in roles}


async def counts_for(session: AsyncSession, post_ids: list[int], user_id: int):
    """Reaction counts, the caller's reactions and visible comment counts for a page."""
    reactions: dict[int, dict[str, int]] = {}
    mine: dict[int, list[str]] = {}
    comments: dict[int, int] = {}
    if not post_ids:
        return reactions, mine, comments
    for pid, key, n in await session.execute(
        select(PostReaction.post_id, PostReaction.emoji, func.count())
        .where(PostReaction.post_id.in_(post_ids))
        .group_by(PostReaction.post_id, PostReaction.emoji)
    ):
        reactions.setdefault(pid, {})[REACTION_GLYPHS.get(key, key)] = n
    for pid, key in await session.execute(
        select(PostReaction.post_id, PostReaction.emoji).where(
            PostReaction.post_id.in_(post_ids), PostReaction.user_id == user_id
        )
    ):
        mine.setdefault(pid, []).append(REACTION_GLYPHS.get(key, key))
    for pid, n in await session.execute(
        select(PostComment.post_id, func.count())
        .where(PostComment.post_id.in_(post_ids), PostComment.deleted_at.is_(None))
        .group_by(PostComment.post_id)
    ):
        comments[pid] = n
    return reactions, mine, comments
