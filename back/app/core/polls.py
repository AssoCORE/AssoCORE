"""Polls (F8): who sees and votes, the three privacy modes, closing, purges,
export and erasure. The routes are in `routes/polls.py`.

Privacy modes:
- `public`: who chose what is shown to those who may see the results.
- `hidden`: counts only, to everyone, admins included. `poll_votes` still
  records who chose what, so a vote can change until closing.

In `public` and `hidden` polls voting again replaces the earlier choices,
unless the creator turned `allow_vote_change` off: then the first vote is final.
- `anonymous`: `poll_participations` records who voted and `poll_option_counts`
  is incremented in the same transaction. No row links a person to an option,
  provided MariaDB's binary log and general query log stay off
  (`warn_if_query_logs_on()` checks at startup). Votes are final, results show
  only after closing, and nothing is published per vote: watching a live count
  change would reveal each vote.

Closing freezes the counts into `poll_option_counts` and `polls.voters_count`,
so results outlive the purge of individual votes and deleted accounts.
"""

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import (
    delete,
    distinct,
    exists,
    false,
    func,
    or_,
    select,
    text,
    true,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.realtime import publish, topic
from app.core.roles import POLL_MANAGERS, POLL_WRITERS, ROLE_ADMIN
from app.core.settings import load_settings
from app.core.worker import poller, utcnow
from app.db.models import (
    Poll,
    PollOption,
    PollOptionCount,
    PollParticipation,
    PollVote,
    User,
    poll_audience_roles,
)

log = logging.getLogger(__name__)

# Below this many voters a closed anonymous poll shows "trop peu de votants":
# with one or two voters, the counts would reveal who chose what.
MIN_ANONYMOUS_VOTERS = int(os.getenv("POLL_ANONYMOUS_MIN_VOTERS", "3"))
# A poll without a closing date closes on its own after this long.
AUTO_CLOSE_AFTER = timedelta(days=365)


def poll_topic(poll_id: int) -> str:
    return f"poll:{poll_id}"


def _role_names(user) -> set[str]:
    return {r.name for r in user.roles}


def is_admin(user) -> bool:
    return ROLE_ADMIN in _role_names(user)


def is_writer(user) -> bool:
    return bool(_role_names(user) & set(POLL_WRITERS))


def is_manager(user, poll: Poll) -> bool:
    """Closes early and sees live counts: the creator, staff, admins."""
    return poll.creator_id == user.id or bool(_role_names(user) & set(POLL_MANAGERS))


def can_edit(user, poll: Poll) -> bool:
    """Edit and delete: the creator, staff, `communication`, admins."""
    return poll.creator_id == user.id or is_writer(user)


def visible_to(user) -> ColumnElement[bool]:
    """The polls `user` may see: those whose audience includes them, their own,
    and every poll for admins."""
    if is_admin(user):
        return true()
    role_ids = [r.id for r in user.roles]
    return or_(
        Poll.audience == "all",
        Poll.creator_id == user.id,
        exists().where(
            poll_audience_roles.c.poll_id == Poll.id,
            poll_audience_roles.c.role_id.in_(role_ids) if role_ids else false(),
        ),
    )


def in_audience(user, poll: Poll) -> bool:
    """May vote: checked against the roles held now, at vote time."""
    if poll.audience == "all":
        return True
    return bool({r.name for r in poll.audience_roles} & _role_names(user))


def can_see(user, poll: Poll) -> bool:
    return is_admin(user) or poll.creator_id == user.id or in_audience(user, poll)


def is_open(poll: Poll, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return poll.closed_at is None and (poll.closes_at is None or poll.closes_at > now)


def is_due(poll: Poll, now: datetime | None = None) -> bool:
    """Past its closing date but not closed (frozen) yet."""
    now = now or utcnow()
    if poll.closed_at is not None:
        return False
    if poll.closes_at is not None:
        return poll.closes_at <= now
    return (
        poll.created_at is not None and _naive(poll.created_at) < now - AUTO_CLOSE_AFTER
    )


def vote_is_final(poll: Poll) -> bool:
    return poll.mode == "anonymous" or not poll.allow_vote_change


def _naive(d: datetime) -> datetime:
    return d.replace(tzinfo=None) if d.tzinfo else d


@topic("poll")
async def _may_follow_poll(session: AsyncSession, user, ident: str) -> bool:
    if not ident.isdigit():
        return False
    poll = await session.get(Poll, int(ident))
    return poll is not None and can_see(user, poll)


# ---------------------------------------------------------------------------
# Voting and closing
# ---------------------------------------------------------------------------


class VoteRefused(Exception):
    def __init__(self, status: int, detail: str):
        self.status, self.detail = status, detail
        super().__init__(detail)


async def has_votes(session: AsyncSession, poll_id: int) -> bool:
    for model in (PollVote, PollParticipation):
        if await session.scalar(select(exists().where(model.poll_id == poll_id))):
            return True
    return False


async def cast_vote(
    session: AsyncSession, poll: Poll, user, option_ids: list[int]
) -> None:
    """Record `user`'s choices and commit. Raises VoteRefused. Never logs the choice."""
    if not is_open(poll):
        raise VoteRefused(409, "The poll is closed")
    if not in_audience(user, poll):
        raise VoteRefused(403, "This poll isn't for you")
    if len(option_ids) > poll.max_choices:
        raise VoteRefused(422, f"At most {poll.max_choices} choice(s)")
    if not set(option_ids) <= {o.id for o in poll.options}:
        raise VoteRefused(422, "Unknown option")

    if poll.mode == "anonymous":
        already = await session.get(PollParticipation, (poll.id, user.id))
        if already is not None:
            raise VoteRefused(409, "You already voted, and an anonymous vote is final")
        # One transaction: who voted, and a +1 on each chosen option, unlinked.
        try:
            session.add(PollParticipation(poll_id=poll.id, user_id=user.id))
            await session.execute(
                update(PollOptionCount)
                .where(PollOptionCount.option_id.in_(option_ids))
                .values(count=PollOptionCount.count + 1)
            )
            await session.commit()
        except IntegrityError:
            # The same person voting twice at once: the participation's key stops it.
            await session.rollback()
            raise VoteRefused(409, "You already voted, and an anonymous vote is final")
        return

    # Until the commit (MariaDB; SQLite has none): two votes from the same person
    # at once would otherwise both pass the check below, or both replace.
    await session.scalar(select(Poll.id).where(Poll.id == poll.id).with_for_update())
    if not poll.allow_vote_change and await session.scalar(
        select(exists().where(PollVote.poll_id == poll.id, PollVote.user_id == user.id))
    ):
        raise VoteRefused(409, "You already voted, and this poll's votes are final")
    await session.execute(
        delete(PollVote).where(PollVote.poll_id == poll.id, PollVote.user_id == user.id)
    )
    now = utcnow()
    session.add_all(
        PollVote(poll_id=poll.id, option_id=o, user_id=user.id, voted_at=now)
        for o in option_ids
    )
    await session.commit()
    await publish(poll_topic(poll.id), "poll.updated", {"poll_id": poll.id})


async def close_poll(session: AsyncSession, poll: Poll) -> bool:
    """Freeze the results and commit. Returns False when it was already closed."""
    if poll.closed_at is not None:
        return False
    if poll.mode == "anonymous":
        voters = await session.scalar(
            select(func.count()).where(PollParticipation.poll_id == poll.id)
        )
    else:
        tally = dict(
            (
                await session.execute(
                    select(PollVote.option_id, func.count())
                    .where(PollVote.poll_id == poll.id)
                    .group_by(PollVote.option_id)
                )
            ).all()
        )
        for option in poll.options:
            row = await session.get(PollOptionCount, option.id)
            if row is None:
                session.add(
                    PollOptionCount(option_id=option.id, count=tally.get(option.id, 0))
                )
            else:
                row.count = tally.get(option.id, 0)
        voters = await session.scalar(
            select(func.count(distinct(PollVote.user_id))).where(
                PollVote.poll_id == poll.id
            )
        )
    poll.voters_count = voters or 0
    poll.closed_at = utcnow()
    await session.commit()
    log.info("Poll %d closed", poll.id)
    await publish(poll_topic(poll.id), "poll.closed", {"poll_id": poll.id})
    return True


async def delete_poll_rows(session: AsyncSession, poll_id: int) -> None:
    """Everything of a poll, without committing. Explicit, as SQLite ignores ON DELETE."""
    options = select(PollOption.id).where(PollOption.poll_id == poll_id)
    await session.execute(
        delete(PollOptionCount).where(PollOptionCount.option_id.in_(options))
    )
    for model in (PollVote, PollParticipation, PollOption):
        await session.execute(delete(model).where(model.poll_id == poll_id))
    await session.execute(
        delete(poll_audience_roles).where(poll_audience_roles.c.poll_id == poll_id)
    )
    await session.execute(delete(Poll).where(Poll.id == poll_id))


# ---------------------------------------------------------------------------
# What a viewer sees
# ---------------------------------------------------------------------------


@dataclass
class Tallies:
    """The vote data of a page of polls, fetched in a few queries."""

    counts: dict[int, int] = field(default_factory=dict)  # option → count
    voters: dict[int, int] = field(default_factory=dict)  # poll → voters (open polls)
    mine: dict[int, list[int]] = field(default_factory=dict)  # poll → my options
    participated: set[int] = field(default_factory=set)  # anonymous polls I voted in
    names: dict[int, list] = field(default_factory=dict)  # option → users (public)


async def tallies(
    session: AsyncSession, polls: list[Poll], user, with_names: bool
) -> Tallies:
    t = Tallies()
    ids = [p.id for p in polls]
    if not ids:
        return t
    frozen = [
        o.id
        for p in polls
        if p.closed_at is not None or p.mode == "anonymous"
        for o in p.options
    ]
    live = [p.id for p in polls if p.closed_at is None and p.mode != "anonymous"]
    if frozen:
        t.counts.update(
            (
                await session.execute(
                    select(PollOptionCount.option_id, PollOptionCount.count).where(
                        PollOptionCount.option_id.in_(frozen)
                    )
                )
            ).all()
        )
    if live:
        t.counts.update(
            (
                await session.execute(
                    select(PollVote.option_id, func.count())
                    .where(PollVote.poll_id.in_(live))
                    .group_by(PollVote.option_id)
                )
            ).all()
        )
        t.voters.update(
            (
                await session.execute(
                    select(PollVote.poll_id, func.count(distinct(PollVote.user_id)))
                    .where(PollVote.poll_id.in_(live))
                    .group_by(PollVote.poll_id)
                )
            ).all()
        )
    anon_open = [p.id for p in polls if p.closed_at is None and p.mode == "anonymous"]
    if anon_open:
        t.voters.update(
            (
                await session.execute(
                    select(PollParticipation.poll_id, func.count())
                    .where(PollParticipation.poll_id.in_(anon_open))
                    .group_by(PollParticipation.poll_id)
                )
            ).all()
        )
    for poll_id, option_id in await session.execute(
        select(PollVote.poll_id, PollVote.option_id).where(
            PollVote.poll_id.in_(ids), PollVote.user_id == user.id
        )
    ):
        t.mine.setdefault(poll_id, []).append(option_id)
    t.participated = set(
        (
            await session.execute(
                select(PollParticipation.poll_id).where(
                    PollParticipation.poll_id.in_(ids),
                    PollParticipation.user_id == user.id,
                )
            )
        ).scalars()
    )
    public = [p.id for p in polls if p.mode == "public"]
    if with_names and public:
        rows = await session.execute(
            select(PollVote.option_id, User)
            .join(User, User.id == PollVote.user_id)
            .where(PollVote.poll_id.in_(public))
            .order_by(User.firstname, User.name, User.id)
        )
        for option_id, voter in rows:
            t.names.setdefault(option_id, []).append(voter)
    return t


def results_visible(user, poll: Poll, has_voted: bool) -> bool:
    if poll.closed_at is not None:
        return True
    if poll.mode == "anonymous":
        return False
    if is_manager(user, poll):
        return True
    return poll.results_visibility == "always" or (
        poll.results_visibility == "after_vote" and has_voted
    )


# ---------------------------------------------------------------------------
# Background jobs (closing, retention)
# ---------------------------------------------------------------------------


async def close_due_polls(
    session: AsyncSession, now: datetime | None = None, batch: int = 50
) -> int:
    now = now or utcnow()
    due = list(
        (
            await session.execute(
                select(Poll)
                .where(
                    Poll.closed_at.is_(None),
                    or_(
                        Poll.closes_at <= now,
                        (Poll.closes_at.is_(None))
                        & (Poll.created_at < now - AUTO_CLOSE_AFTER),
                    ),
                )
                .limit(batch)
            )
        ).scalars()
    )
    for poll in due:
        await close_poll(session, poll)
    return len(due)


async def purge_poll_votes(
    session: AsyncSession, days: int, now: datetime | None = None, batch: int = 50
) -> int:
    """Delete who voted for what (and who voted, and who asked) in polls closed
    more than `days` ago. The frozen results stay."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    has_people = or_(
        exists().where(PollVote.poll_id == Poll.id),
        exists().where(PollParticipation.poll_id == Poll.id),
        Poll.creator_id.is_not(None),
    )
    ids = list(
        (
            await session.execute(
                select(Poll.id).where(Poll.closed_at < cutoff, has_people).limit(batch)
            )
        ).scalars()
    )
    if ids:
        await session.execute(delete(PollVote).where(PollVote.poll_id.in_(ids)))
        await session.execute(
            delete(PollParticipation).where(PollParticipation.poll_id.in_(ids))
        )
        await session.execute(
            update(Poll).where(Poll.id.in_(ids)).values(creator_id=None)
        )
    await session.commit()
    return len(ids)


@poller("close_due_polls")
async def _close_due(session: AsyncSession) -> int:
    return await close_due_polls(session)


@poller("purge_poll_votes", every=timedelta(days=1))
async def _purge_votes_daily(session: AsyncSession) -> int:
    return await purge_poll_votes(
        session, (await load_settings(session)).poll_vote_retention_days
    )


async def warn_if_query_logs_on(session: AsyncSession) -> None:
    """Anonymous polls stay anonymous only while MariaDB records no statements:
    the binary log or the general query log would link each participation to its
    count update. Warn loudly at startup if either is on."""
    if session.bind.dialect.name not in ("mysql", "mariadb"):
        return
    try:
        log_bin, general_log = (
            await session.execute(text("SELECT @@log_bin, @@general_log"))
        ).one()
    except Exception:
        log.warning("Could not check MariaDB's binary and general logs")
        return
    if int(log_bin or 0) or int(general_log or 0):
        log.error(
            "MariaDB's binary log or general query log is on: anonymous polls are NOT anonymous. "
            "Turn both off (see k8s/07-database/mariadb-config.yaml)"
        )


# ---------------------------------------------------------------------------
# Export and erasure (GDPR art. 15, 17, 20)
# ---------------------------------------------------------------------------


@export_section("polls")
async def _export_polls(session: AsyncSession, user) -> dict:
    """The user's polls, their choices in public and hidden polls, and only that
    they took part in anonymous ones: the choice is unknowable by design."""
    created = (
        await session.execute(
            select(Poll.id, Poll.question, Poll.created_at)
            .where(Poll.creator_id == user.id)
            .order_by(Poll.created_at, Poll.id)
        )
    ).all()
    votes = (
        await session.execute(
            select(Poll.id, Poll.question, PollOption.label, PollVote.voted_at)
            .join(PollVote, PollVote.poll_id == Poll.id)
            .join(PollOption, PollOption.id == PollVote.option_id)
            .where(PollVote.user_id == user.id)
            .order_by(Poll.id, PollOption.position)
        )
    ).all()
    by_poll: dict[int, dict] = {}
    for poll_id, question, label, voted_at in votes:
        entry = by_poll.setdefault(
            poll_id,
            {
                "poll_id": poll_id,
                "question": question,
                "choices": [],
                "voted_at": voted_at.isoformat(),
            },
        )
        entry["choices"].append(label)
    participated = (
        await session.execute(
            select(Poll.id, Poll.question)
            .join(PollParticipation, PollParticipation.poll_id == Poll.id)
            .where(PollParticipation.user_id == user.id)
            .order_by(Poll.id)
        )
    ).all()
    return {
        "created": [
            {"id": i, "question": q, "created_at": c.isoformat()} for i, q, c in created
        ],
        "votes": list(by_poll.values()),
        "anonymous_participations": [
            {"poll_id": i, "question": q} for i, q in participated
        ],
    }


@erasure_step("polls")
async def _erase_polls(session: AsyncSession, user) -> None:
    """The user's votes and participations go. Open public and hidden polls
    recount from the votes left; closed ones keep their frozen results. An open
    anonymous poll keeps its tally: nothing says which options were theirs.
    Polls they created stay, without their creator."""
    await session.execute(delete(PollVote).where(PollVote.user_id == user.id))
    await session.execute(
        delete(PollParticipation).where(PollParticipation.user_id == user.id)
    )
    await session.execute(
        update(Poll).where(Poll.creator_id == user.id).values(creator_id=None)
    )
