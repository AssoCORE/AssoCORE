"""The activity feed (F9): posts, comments, reactions and images.

Every logged-in member reads the posts meant for them (`visible_to()`, in SQL).
Staff, `communication` and admins write; authors edit and delete their own
posts, `communication` and admins any post, and only they pin. The rules and
the purges are in `core/feed.py`.
"""

import asyncio
import logging
import posixpath
import uuid
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core import feed as rules
from app.core.dependencies import get_current_user, require_roles
from app.core.images import InvalidImage, reencode
from app.core.notifications import upsert_notification
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import FEED_MODERATORS, FEED_WRITERS
from app.db.database import get_session
from app.db.models import (
    Post,
    PostComment,
    PostCommentRevision,
    PostImage,
    PostNotification,
    PostReaction,
    User,
)
from app.schemas.classes import Page
from app.schemas.feed import (
    MAX_IMAGES_PER_POST,
    CommentIn,
    CommentOut,
    CommentRevisionOut,
    PostCreate,
    PostImageOut,
    PostOut,
    PostUpdate,
)
from app.schemas.members import MemberCard

log = logging.getLogger(__name__)

router = APIRouter(prefix="/feed", tags=["feed"])

writer = require_roles(*FEED_WRITERS)
moderator = require_roles(*FEED_MODERATORS)

# Re-encoded images are at most this big; uploads are read up to RAW_MAX first.
IMAGE_MAX_BYTES = 2 * 1024 * 1024
RAW_MAX_BYTES = 20 * 1024 * 1024
# Unpublished uploads one person may hold at once.
MAX_DRAFT_IMAGES = 2 * MAX_IMAGES_PER_POST


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _not_found(what: str = "Post") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found"
    )


async def _readable_post(session: AsyncSession, post_id: int, user: User) -> Post:
    """The post, or 404 when it doesn't exist or isn't meant for `user` (the
    same answer, so restricted posts don't reveal they exist)."""
    post = (
        await session.execute(select(Post).where(Post.id == post_id))
    ).scalar_one_or_none()
    if post is None or not rules.can_read(user, post):
        raise _not_found()
    return post


async def _out(session: AsyncSession, posts: list[Post], user: User) -> list[PostOut]:
    reactions, mine, comments = await rules.counts_for(
        session, [p.id for p in posts], user.id
    )
    return [
        PostOut(
            id=p.id,
            kind=p.kind,
            author=MemberCard.model_validate(p.author) if p.author else None,
            title=p.title,
            body_md=p.body_md,
            audience=p.audience,
            audience_roles=sorted(r.name for r in p.audience_roles),
            pinned=p.pinned,
            comments_enabled=p.comments_enabled,
            event_id=p.event_id,
            poll_id=p.poll_id,
            newsletter_id=p.newsletter_id,
            images=[PostImageOut.model_validate(i) for i in p.images],
            reactions=reactions.get(p.id, {}),
            my_reactions=mine.get(p.id, []),
            comment_count=comments.get(p.id, 0),
            created_at=p.created_at,
            updated_at=p.updated_at,
            edited_at=p.edited_at,
        )
        for p in posts
    ]


async def _one_out(session: AsyncSession, post_id: int, user: User) -> PostOut:
    return (await _out(session, [await _readable_post(session, post_id, user)], user))[
        0
    ]


async def _audience_roles(session: AsyncSession, names: list[str]):
    roles, unknown = await rules.known_roles(session, names)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown role(s): {', '.join(sorted(unknown))}",
        )
    return roles


async def _set_images(
    session: AsyncSession, post: Post, image_ids: list[int], user: User
) -> list[str]:
    """Make `image_ids` the post's images, in that order: its own images and the
    caller's unpublished uploads. Returns the files of the images dropped."""
    if not image_ids and not post.images:
        return []
    rows = {
        i.id: i
        for i in (
            await session.execute(select(PostImage).where(PostImage.id.in_(image_ids)))
        ).scalars()
    }
    for image_id in image_ids:
        image = rows.get(image_id)
        own_draft = (
            image is not None and image.post_id is None and image.uploaded_by == user.id
        )
        attached_here = (
            image is not None and post.id is not None and image.post_id == post.id
        )
        if not (own_draft or attached_here):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Image {image_id} can't be attached to this post",
            )
    dropped = [i for i in post.images if i.id not in rows]
    for i in dropped:
        await session.delete(i)
    post.images = [rows[i] for i in image_ids]
    for position, image in enumerate(post.images):
        image.position = position
    return [i.nc_path for i in dropped]


# ---------------------------------------------------------------------------
# Posts
# ---------------------------------------------------------------------------


@router.get(
    "/",
    response_model=Page[PostOut],
    summary="The feed: pinned posts first, then newest",
)
async def list_posts(
    limit: int = limit_param(20),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Post)
        .where(rules.visible_to(current_user))
        .order_by(Post.pinned.desc(), Post.created_at.desc(), Post.id.desc())
    )
    page = await paginate(session, stmt, limit, offset)
    page["items"] = await _out(session, page["items"], current_user)
    return page


@router.get("/{post_id}", response_model=PostOut, summary="One post")
async def get_post(
    post_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return await _one_out(session, post_id, current_user)


@router.post(
    "/",
    response_model=PostOut,
    status_code=status.HTTP_201_CREATED,
    summary="Publish a post (staff, communication, admin)",
)
async def create_post(
    body: PostCreate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    roles = await _audience_roles(session, body.audience_roles)
    now = _now()
    post = Post(
        kind="post",
        author_id=current_user.id,
        title=body.title,
        body_md=body.body_md,
        audience=body.audience,
        audience_roles=roles,
        comments_enabled=body.comments_enabled,
        created_at=now,
        updated_at=now,
        images=[],
    )
    session.add(post)
    await _set_images(session, post, body.image_ids, current_user)
    await session.commit()
    log.info("User %d published post %d", current_user.id, post.id)
    await rules.publish_to(
        rules.channels_of(post), "post.created", {"post_id": post.id}
    )
    return await _one_out(session, post.id, current_user)


@router.put(
    "/{post_id}",
    response_model=PostOut,
    summary="Edit a post (its author, communication, admin)",
)
async def update_post(
    post_id: int,
    body: PostUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    post = await _readable_post(session, post_id, current_user)
    if not rules.can_manage(current_user, post):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your post"
        )
    changes = body.model_dump(exclude_unset=True)
    if post.kind != "post" and set(changes) - {"comments_enabled"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Automatic entries can only have their comments turned on or off",
        )
    before = rules.channels_of(post)

    edited = False
    if "title" in changes and changes["title"] != post.title:
        post.title, edited = changes["title"], True
    if changes.get("body_md") is not None and changes["body_md"] != post.body_md:
        post.body_md, edited = changes["body_md"], True
    if body.comments_enabled is not None:
        post.comments_enabled = body.comments_enabled
    audience = body.audience or post.audience
    names = (
        body.audience_roles
        if body.audience_roles is not None
        else [r.name for r in post.audience_roles]
    )
    if audience == "roles" and not names:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="audience_roles is required when audience is 'roles'",
        )
    post.audience = audience
    post.audience_roles = (
        await _audience_roles(session, names) if audience == "roles" else []
    )
    dropped: list[str] = []
    if body.image_ids is not None:
        old = [i.id for i in post.images]
        dropped = await _set_images(session, post, body.image_ids, current_user)
        edited = edited or old != body.image_ids
    post.updated_at = _now()
    if edited:
        post.edited_at = post.updated_at
    await session.commit()
    await rules.remove_files(dropped)
    channels = list(dict.fromkeys(before + rules.channels_of(post)))
    await rules.publish_to(channels, "post.updated", {"post_id": post.id})
    return await _one_out(session, post.id, current_user)


@router.delete(
    "/{post_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a post (its author, communication, admin)",
)
async def delete_post(
    post_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    post = await _readable_post(session, post_id, current_user)
    if not rules.can_manage(current_user, post):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your post"
        )
    channels = rules.channels_of(post)
    paths = await rules.delete_posts(session, [post.id])
    await session.commit()
    log.info("User %d deleted post %d", current_user.id, post_id)
    await rules.remove_files(paths)
    await rules.publish_to(channels, "post.deleted", {"post_id": post_id})


async def _pin(
    session: AsyncSession, post_id: int, user: User, pinned: bool
) -> PostOut:
    post = await _readable_post(session, post_id, user)
    post.pinned = pinned
    await session.commit()
    await rules.publish_to(
        rules.channels_of(post), "post.updated", {"post_id": post.id}
    )
    return await _one_out(session, post.id, user)


@router.post(
    "/{post_id}/pin",
    response_model=PostOut,
    summary="Pin a post (communication, admin)",
)
async def pin_post(
    post_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(moderator),
):
    return await _pin(session, post_id, current_user, True)


@router.delete(
    "/{post_id}/pin",
    response_model=PostOut,
    summary="Unpin a post (communication, admin)",
)
async def unpin_post(
    post_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(moderator),
):
    return await _pin(session, post_id, current_user, False)


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


async def _store_image(
    session: AsyncSession, upload: UploadFile, user: User, post: Post | None
) -> PostImage:
    raw = await upload.read(RAW_MAX_BYTES + 1)
    if len(raw) > RAW_MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="Image too large"
        )
    try:
        # In a thread: decoding, resizing and encoding take up to a second, and
        # would hold every other request meanwhile.
        image = await asyncio.to_thread(reencode, raw, IMAGE_MAX_BYTES)
    except InvalidImage as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e)
        )

    stem = posixpath.splitext(
        posixpath.basename((upload.filename or "").replace("\\", "/"))
    )[0]
    filename = f"{(stem.strip() or 'image')[:200]}.{image.extension}"
    path = f"{rules.FEED_FOLDER}/{uuid.uuid4().hex}.{image.extension}"
    try:
        await app_files.put(path, image.data)
    except Exception:
        log.warning("Could not store a feed image for user %d", user.id, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File storage unavailable",
        )

    row = PostImage(
        post_id=post.id if post else None,
        position=len(post.images) if post else 0,
        uploaded_by=user.id,
        filename=filename,
        content_type=image.content_type,
        size=len(image.data),
        nc_path=path,
    )
    session.add(row)
    if post is not None:
        # Through the relationship too, so a `post.images` already loaded in this
        # session includes it.
        post.images.append(row)
    await session.commit()
    return row


@router.post(
    "/images",
    response_model=PostImageOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload an image for a post being written; attach it with image_ids",
)
async def upload_draft_image(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    drafts = await session.scalar(
        select(func.count()).where(
            PostImage.post_id.is_(None), PostImage.uploaded_by == current_user.id
        )
    )
    if drafts >= MAX_DRAFT_IMAGES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Too many unpublished images"
        )
    return await _store_image(session, file, current_user, None)


@router.post(
    "/{post_id}/images",
    response_model=PostImageOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add an image to a post (its author, communication, admin)",
)
async def upload_post_image(
    post_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    post = await _readable_post(session, post_id, current_user)
    if not rules.can_manage(current_user, post):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your post"
        )
    if post.kind != "post":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Automatic entries have no images",
        )
    if len(post.images) >= MAX_IMAGES_PER_POST:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A post has at most 10 images"
        )
    row = await _store_image(session, file, current_user, post)
    post.updated_at = post.edited_at = _now()
    await session.commit()
    await rules.publish_to(
        rules.channels_of(post), "post.updated", {"post_id": post.id}
    )
    return row


@router.get("/image/{image_id}", summary="An image, for those who may read its post")
async def get_image(
    image_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    image = await session.get(PostImage, image_id)
    if image is None:
        raise _not_found("Image")
    if image.post_id is None:
        if image.uploaded_by != current_user.id:
            raise _not_found("Image")
    else:
        post = await session.get(Post, image.post_id)
        if post is None or not rules.can_read(current_user, post):
            raise _not_found("Image")
    try:
        data = await app_files.get(image.nc_path)
    except Exception:
        log.warning("Could not read feed image %d", image_id, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File storage unavailable",
        )
    return Response(
        content=data,
        media_type=image.content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


# ---------------------------------------------------------------------------
# Reactions
# ---------------------------------------------------------------------------


def _reaction(emoji: str) -> str:
    key = rules.reaction_key(emoji)
    if key is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown reaction"
        )
    return key


@router.put(
    "/{post_id}/reactions/{emoji}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="React to a post",
)
async def add_reaction(
    post_id: int,
    emoji: str,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    key = _reaction(emoji)
    post = await _readable_post(session, post_id, current_user)
    if await session.get(PostReaction, (post.id, current_user.id, key)) is None:
        session.add(PostReaction(post_id=post.id, user_id=current_user.id, emoji=key))
        await session.commit()
        await rules.publish_to(
            rules.channels_of(post), "post.updated", {"post_id": post.id}
        )


@router.delete(
    "/{post_id}/reactions/{emoji}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Take a reaction back",
)
async def remove_reaction(
    post_id: int,
    emoji: str,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    key = _reaction(emoji)
    post = await _readable_post(session, post_id, current_user)
    row = await session.get(PostReaction, (post.id, current_user.id, key))
    if row is not None:
        await session.delete(row)
        await session.commit()
        await rules.publish_to(
            rules.channels_of(post), "post.updated", {"post_id": post.id}
        )


@router.get(
    "/{post_id}/reactions/{emoji}",
    response_model=Page[MemberCard],
    summary="Who reacted with this emoji",
)
async def who_reacted(
    post_id: int,
    emoji: str,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    key = _reaction(emoji)
    post = await _readable_post(session, post_id, current_user)
    stmt = (
        select(User)
        .join(PostReaction, PostReaction.user_id == User.id)
        .where(PostReaction.post_id == post.id, PostReaction.emoji == key)
        .order_by(User.firstname, User.name, User.id)
    )
    return await paginate(session, stmt, limit, offset)


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------


def _comment_out(c: PostComment, user: User) -> CommentOut:
    deleted = c.deleted_at is not None
    show = not deleted or rules.is_moderator(user)
    return CommentOut(
        id=c.id,
        post_id=c.post_id,
        author=MemberCard.model_validate(c.author) if c.author and show else None,
        body=c.body if show else None,
        deleted=deleted,
        created_at=c.created_at,
        edited_at=c.edited_at,
    )


async def _readable_comment(
    session: AsyncSession, comment_id: int, user: User
) -> tuple[PostComment, Post]:
    comment = await session.get(PostComment, comment_id)
    if comment is None:
        raise _not_found("Comment")
    post = await session.get(Post, comment.post_id)
    if post is None or not rules.can_read(user, post):
        raise _not_found("Comment")
    return comment, post


@router.get(
    "/{post_id}/comments",
    response_model=Page[CommentOut],
    summary="A post's comments, oldest first",
)
async def list_comments(
    post_id: int,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    post = await _readable_post(session, post_id, current_user)
    stmt = (
        select(PostComment)
        .where(PostComment.post_id == post.id)
        .order_by(PostComment.created_at, PostComment.id)
    )
    return await paginate(
        session, stmt, limit, offset, lambda c: _comment_out(c, current_user)
    )


async def _tell_author(session: AsyncSession, post: Post, commenter_id: int) -> None:
    """One notification per post for new comments, updated in place."""
    if post.author_id is None or post.author_id == commenter_id:
        return
    known = await session.get(PostNotification, post.id)

    async def remember(notification_id: int) -> None:
        await session.merge(
            PostNotification(post_id=post.id, notification_id=notification_id)
        )

    what = f'"{post.title}"' if post.title else "your post"
    await upsert_notification(
        session,
        post.author_id,
        f"New comments on {what}",
        replaces=known.notification_id if known else None,
        link=f"/?post={post.id}",
        from_id=commenter_id,
        on_created=remember,
    )


@router.post(
    "/{post_id}/comments",
    response_model=CommentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Comment on a post",
)
async def add_comment(
    post_id: int,
    body: CommentIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    post = await _readable_post(session, post_id, current_user)
    if not post.comments_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Comments are turned off"
        )
    comment = PostComment(
        post_id=post.id, author_id=current_user.id, body=body.body, created_at=_now()
    )
    session.add(comment)
    await session.commit()
    await session.refresh(comment, ["author"])
    channels = rules.channels_of(post)
    out = _comment_out(comment, current_user)
    await rules.publish_to(
        channels, "comment.created", {"post_id": post.id, "comment_id": comment.id}
    )
    await _tell_author(session, post, current_user.id)
    return out


@router.put(
    "/comment/{comment_id}", response_model=CommentOut, summary="Edit your comment"
)
async def edit_comment(
    comment_id: int,
    body: CommentIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    comment, post = await _readable_comment(session, comment_id, current_user)
    if comment.author_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your comment"
        )
    if comment.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Comment deleted"
        )
    if body.body != comment.body:
        session.add(
            PostCommentRevision(
                comment_id=comment.id,
                body=comment.body,
                created_at=comment.edited_at or comment.created_at,
            )
        )
        comment.body = body.body
        comment.edited_at = _now()
        await session.commit()
        await rules.publish_to(
            rules.channels_of(post),
            "comment.updated",
            {"post_id": post.id, "comment_id": comment.id},
        )
    return _comment_out(comment, current_user)


@router.delete(
    "/comment/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a comment (its author, communication, admin)",
)
async def delete_comment(
    comment_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    comment, post = await _readable_comment(session, comment_id, current_user)
    if comment.author_id != current_user.id and not rules.is_moderator(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not your comment"
        )
    if comment.deleted_at is None:
        comment.deleted_at, comment.deleted_by = _now(), current_user.id
        await session.commit()
        log.info("User %d deleted comment %d", current_user.id, comment_id)
        await rules.publish_to(
            rules.channels_of(post),
            "comment.deleted",
            {"post_id": post.id, "comment_id": comment.id},
        )


@router.get(
    "/comment/{comment_id}/revisions",
    response_model=Page[CommentRevisionOut],
    summary="A comment's earlier versions, oldest first",
)
async def comment_revisions(
    comment_id: int,
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    comment, _ = await _readable_comment(session, comment_id, current_user)
    if comment.deleted_at is not None and not rules.is_moderator(current_user):
        raise _not_found("Comment")
    stmt = (
        select(PostCommentRevision)
        .where(PostCommentRevision.comment_id == comment.id)
        .order_by(PostCommentRevision.created_at, PostCommentRevision.id)
    )
    return await paginate(session, stmt, limit, offset)
