"""Polls (F8): create, vote, close, results by privacy mode.

Every member sees the polls whose audience includes them. Staff,
`communication` and admins create, edit (before the first vote) and delete;
the creator, staff and admins close early. The rules are in `core/polls.py`.
"""

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import feed
from app.core import polls as rules
from app.core.dependencies import get_current_user, require_roles
from app.core.notifications import notify_many
from app.core.pagination import limit_param, offset_param, paginate
from app.core.realtime import publish
from app.core.roles import POLL_WRITERS
from app.core.worker import utcnow
from app.db.database import get_session
from app.db.models import Poll, PollOption, PollOptionCount, Role, User
from app.schemas.classes import Page
from app.schemas.members import MemberCard
from app.schemas.polls import PollCreate, PollOptionOut, PollOut, PollUpdate, VoteIn

log = logging.getLogger(__name__)

router = APIRouter(prefix="/poll", tags=["poll"])

writer = require_roles(*POLL_WRITERS)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Poll not found")


def _link(poll_id: int) -> str:
    return f"/poll?poll={poll_id}"


async def _visible_poll(session: AsyncSession, poll_id: int, user: User) -> Poll:
    """The poll, closed first if its date has passed; 404 when the caller may not see it."""
    poll = await session.get(Poll, poll_id)
    if poll is None or not rules.can_see(user, poll):
        raise _not_found()
    if rules.is_due(poll):
        await rules.close_poll(session, poll)
    return poll


async def _out(
    session: AsyncSession, polls: list[Poll], user: User, with_names: bool
) -> list[PollOut]:
    t = await rules.tallies(session, polls, user, with_names)
    result = []
    for p in polls:
        anonymous = p.mode == "anonymous"
        mine = [] if anonymous else sorted(t.mine.get(p.id, []))
        has_voted = p.id in t.participated if anonymous else bool(mine)
        visible = rules.results_visible(user, p, has_voted)
        closed = p.closed_at is not None
        voters = p.voters_count if closed else t.voters.get(p.id, 0)
        too_few = closed and anonymous and (voters or 0) < rules.MIN_ANONYMOUS_VOTERS
        show_counts = visible and not too_few
        show_voters = visible or (rules.is_manager(user, p) and not closed)
        open_ = rules.is_open(p)
        result.append(
            PollOut(
                id=p.id,
                question=p.question,
                description=p.description,
                mode=p.mode,
                max_choices=p.max_choices,
                allow_vote_change=not rules.vote_is_final(p),
                results_visibility=p.results_visibility,
                audience=p.audience,
                audience_roles=sorted(r.name for r in p.audience_roles),
                announce_in_feed=p.announce_in_feed,
                closes_at=p.closes_at,
                closed_at=p.closed_at,
                created_at=p.created_at,
                creator=MemberCard.model_validate(p.creator) if p.creator else None,
                is_open=open_,
                can_vote=open_
                and rules.in_audience(user, p)
                and not (has_voted and rules.vote_is_final(p)),
                can_manage=rules.can_edit(user, p),
                has_voted=has_voted,
                my_votes=mine,
                results_visible=show_counts,
                voters_count=voters if show_voters else None,
                too_few_voters=too_few,
                options=[
                    PollOptionOut(
                        id=o.id,
                        label=o.label,
                        position=o.position,
                        count=t.counts.get(o.id, 0) if show_counts else None,
                        voters=(
                            [
                                MemberCard.model_validate(u)
                                for u in t.names.get(o.id, [])
                            ]
                            if with_names and show_counts and p.mode == "public"
                            else None
                        ),
                    )
                    for o in p.options
                ],
            )
        )
    return result


async def _one_out(session: AsyncSession, poll: Poll, user: User) -> PollOut:
    return (await _out(session, [poll], user, with_names=True))[0]


async def _roles(session: AsyncSession, names: list[str]) -> list[Role]:
    roles, unknown = await feed.known_roles(session, names)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown role(s): {', '.join(sorted(unknown))}",
        )
    return roles


def _check_closing(body: PollCreate) -> None:
    if body.closes_at is not None and body.closes_at <= utcnow():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="closes_at must be in the future",
        )


def _apply(poll: Poll, body: PollCreate, roles: list[Role]) -> None:
    poll.question = body.question
    poll.description = body.description
    poll.mode = body.mode
    poll.max_choices = body.max_choices
    poll.allow_vote_change = body.allow_vote_change
    poll.results_visibility = body.results_visibility
    poll.audience = body.audience
    poll.audience_roles = roles
    poll.announce_in_feed = body.announce_in_feed
    poll.closes_at = body.closes_at
    poll.options = [
        PollOption(label=label, position=i) for i, label in enumerate(body.options)
    ]


async def _audience_ids(session: AsyncSession, poll: Poll) -> list[int]:
    stmt = select(User.id)
    if poll.audience == "roles":
        stmt = stmt.where(
            User.roles.any(Role.id.in_([r.id for r in poll.audience_roles]))
        )
    return list((await session.execute(stmt)).scalars())


async def _sync_feed(session: AsyncSession, poll: Poll) -> dict[int, list[str]]:
    """Bring the poll's feed entry in line, without committing. Returns the
    entries removed, with the channels to tell."""
    entries = await feed.entries_for(session, poll_id=poll.id)
    if poll.announce_in_feed:
        feed.poll_entry(session, poll, entries[0] if entries else None)
        entries = entries[1:]
    removed = {e.id: feed.channels_of(e) for e in entries}
    await feed.delete_posts(session, list(removed))
    return removed


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get(
    "/", response_model=Page[PollOut], summary="The polls meant for me, newest first"
)
async def list_polls(
    status_: Literal["open", "closed"] | None = Query(None, alias="status"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    # Close what is due first, so "open" and "closed" agree with the results shown.
    await rules.close_due_polls(session)
    stmt = select(Poll).where(rules.visible_to(current_user))
    now = utcnow()
    is_open = Poll.closed_at.is_(None) & or_(
        Poll.closes_at.is_(None), Poll.closes_at > now
    )
    if status_ == "open":
        stmt = stmt.where(is_open)
    elif status_ == "closed":
        stmt = stmt.where(~is_open)
    page = await paginate(
        session, stmt.order_by(Poll.created_at.desc(), Poll.id.desc()), limit, offset
    )
    page["items"] = await _out(session, page["items"], current_user, with_names=False)
    return page


@router.get(
    "/{poll_id}",
    response_model=PollOut,
    summary="One poll, with what I may see of its results",
)
async def get_poll(
    poll_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return await _one_out(
        session, await _visible_poll(session, poll_id, current_user), current_user
    )


@router.post(
    "/",
    response_model=PollOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a poll (staff, communication, admin)",
)
async def create_poll(
    body: PollCreate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    _check_closing(body)
    poll = Poll(creator_id=current_user.id, created_at=utcnow())
    _apply(poll, body, await _roles(session, body.audience_roles))
    session.add(poll)
    await session.flush()
    if poll.mode == "anonymous":
        session.add_all(PollOptionCount(option_id=o.id, count=0) for o in poll.options)
    entry = feed.poll_entry(session, poll) if poll.announce_in_feed else None
    await session.commit()
    log.info("User %d created poll %d", current_user.id, poll.id)

    if entry is not None:
        await feed.publish_to(
            feed.channels_of(entry), "post.created", {"post_id": entry.id}
        )
    audience = [
        uid for uid in await _audience_ids(session, poll) if uid != current_user.id
    ]
    await notify_many(
        session,
        audience,
        f'New poll: "{poll.question}"',
        from_id=current_user.id,
        link=_link(poll.id),
    )
    return await _one_out(session, poll, current_user)


@router.put(
    "/{poll_id}", response_model=PollOut, summary="Edit a poll, before its first vote"
)
async def update_poll(
    poll_id: int,
    body: PollUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    poll = await _visible_poll(session, poll_id, current_user)
    if not rules.can_edit(current_user, poll):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed")
    if poll.closed_at is not None or await rules.has_votes(session, poll.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="The poll already has votes"
        )
    _check_closing(body)
    old_options = [o.id for o in poll.options]
    _apply(poll, body, await _roles(session, body.audience_roles))
    await session.flush()
    await session.execute(
        PollOptionCount.__table__.delete().where(
            PollOptionCount.option_id.in_(old_options)
        )
    )
    if poll.mode == "anonymous":
        session.add_all(PollOptionCount(option_id=o.id, count=0) for o in poll.options)
    removed = await _sync_feed(session, poll)
    await session.commit()
    await publish(rules.poll_topic(poll.id), "poll.updated", {"poll_id": poll.id})
    for post_id, targets in removed.items():
        await feed.publish_to(targets, "post.deleted", {"post_id": post_id})
    return await _one_out(session, poll, current_user)


@router.delete(
    "/{poll_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a poll"
)
async def delete_poll(
    poll_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(writer),
):
    poll = await session.get(Poll, poll_id)
    if poll is None or not rules.can_see(current_user, poll):
        raise _not_found()
    if not rules.can_edit(current_user, poll):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed")
    entries = await feed.entries_for(session, poll_id=poll.id)
    channels = {e.id: feed.channels_of(e) for e in entries}
    await feed.delete_posts(session, list(channels))
    await rules.delete_poll_rows(session, poll.id)
    await session.commit()
    log.info("User %d deleted poll %d", current_user.id, poll_id)
    await publish(rules.poll_topic(poll_id), "poll.deleted", {"poll_id": poll_id})
    for post_id, targets in channels.items():
        await feed.publish_to(targets, "post.deleted", {"post_id": post_id})


@router.post(
    "/{poll_id}/vote",
    response_model=PollOut,
    summary="Vote; replaces my earlier choices unless the poll's votes are final",
)
async def vote(
    poll_id: int,
    body: VoteIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    poll = await _visible_poll(session, poll_id, current_user)
    try:
        await rules.cast_vote(session, poll, current_user, body.option_ids)
    except rules.VoteRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)
    return await _one_out(session, poll, current_user)


@router.post(
    "/{poll_id}/close",
    response_model=PollOut,
    summary="Close a poll now (creator, staff, admin)",
)
async def close(
    poll_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    poll = await _visible_poll(session, poll_id, current_user)
    if not rules.is_manager(current_user, poll):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed")
    if not await rules.close_poll(session, poll):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Already closed"
        )
    return await _one_out(session, poll, current_user)
