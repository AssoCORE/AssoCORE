"""F8: polls — privacy modes, results visibility, audience, closing, feed
announcement, real time, retention, export and erasure."""

import itertools
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import func, select

from app.core import polls as polls_mod
from app.core.realtime import may_listen
from app.core.worker import utcnow
from app.db.models import (
    Notification,
    Poll,
    PollOptionCount,
    PollParticipation,
    PollVote,
    User,
)
from tests.test_roles import _auth, _grant, _register_and_login

_n = itertools.count()


async def _user(client, db_session, *roles, prefix="poll"):
    user, tokens = await _register_and_login(client, f"{prefix}{next(_n)}")
    for role in roles:
        await _grant(db_session, user["id"], role)
    return user, _auth(tokens)


async def _poll(client, headers, **overrides) -> dict:
    body = {"question": f"Q{next(_n)}?", "options": ["Yes", "No", "Maybe"], **overrides}
    resp = await client.post("/poll/", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _vote(client, headers, poll, *labels):
    ids = [o["id"] for o in poll["options"] if o["label"] in labels]
    return await client.post(
        f"/poll/{poll['id']}/vote", json={"option_ids": ids}, headers=headers
    )


async def _get(client, headers, poll) -> dict:
    resp = await client.get(f"/poll/{poll['id']}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _counts(poll: dict) -> dict:
    return {o["label"]: o["count"] for o in poll["options"]}


# --- creating ---


async def test_writers_create_and_the_audience_is_told(client, db_session):
    creator, staff = await _user(client, db_session, "staff")
    member, member_h = await _user(client, db_session)

    poll = await _poll(client, staff, question="Picnic or bowling?")

    assert poll["creator"]["id"] == creator["id"] and poll["can_vote"] is True
    assert (
        await client.post(
            "/poll/", json={"question": "x", "options": ["a", "b"]}, headers=member_h
        )
    ).status_code == 403
    notes = (await client.get("/user/notification/", headers=member_h)).json()["items"]
    told = [n for n in notes if "Picnic or bowling?" in n["message"]]
    assert told and told[0]["link"] == f"/poll?poll={poll['id']}"


async def test_invalid_polls_are_refused(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    for bad in (
        {"options": ["Only one"]},
        {"options": ["Same", "same"]},
        {"options": ["a", "b"], "max_choices": 3},
        {"options": ["a", "b"], "closes_at": past},
        {"options": ["a", "b"], "audience": "roles"},
        {"options": ["a", "b"], "audience": "roles", "audience_roles": ["nope"]},
    ):
        resp = await client.post(
            "/poll/", json={"question": "Q?", **bad}, headers=staff
        )
        assert resp.status_code == 422, bad


async def test_announcing_puts_the_poll_in_the_feed_with_its_audience(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    poll = await _poll(
        client, staff, announce_in_feed=True, audience="roles", audience_roles=["staff"]
    )

    feed = (await client.get("/feed/?limit=200", headers=staff)).json()["items"]
    entry = next(p for p in feed if p["poll_id"] == poll["id"])
    assert entry["kind"] == "poll" and entry["audience_roles"] == ["staff"]
    assert (await client.get(f"/feed/{entry['id']}", headers=member)).status_code == 404

    assert (
        await client.delete(f"/poll/{poll['id']}", headers=staff)
    ).status_code == 204
    assert (await client.get(f"/feed/{entry['id']}", headers=staff)).status_code == 404


# --- public and hidden ---


async def test_public_results_after_voting_with_names(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    alice, alice_h = await _user(client, db_session)
    _, bob_h = await _user(client, db_session)
    poll = await _poll(client, staff, mode="public", results_visibility="after_vote")

    assert (await _vote(client, alice_h, poll, "Yes")).status_code == 200
    before = await _get(client, bob_h, poll)
    assert before["results_visible"] is False and _counts(before)["Yes"] is None

    after = (await _vote(client, bob_h, poll, "No")).json()
    assert after["results_visible"] is True
    assert _counts(after) == {"Yes": 1, "No": 1, "Maybe": 0}
    yes = next(o for o in after["options"] if o["label"] == "Yes")
    assert [v["id"] for v in yes["voters"]] == [alice["id"]]
    assert set(yes["voters"][0]) == {"id", "firstname", "name", "username"}

    changed = (await _vote(client, alice_h, poll, "Maybe")).json()
    assert _counts(changed) == {"Yes": 0, "No": 1, "Maybe": 1}
    assert changed["my_votes"] == [
        next(o["id"] for o in poll["options"] if o["label"] == "Maybe")
    ]


async def test_the_creator_can_make_votes_final(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, alice_h = await _user(client, db_session)
    assert (await _poll(client, staff))["allow_vote_change"] is True
    poll = await _poll(client, staff, mode="hidden", allow_vote_change=False)
    assert poll["allow_vote_change"] is False

    voted = (await _vote(client, alice_h, poll, "Yes")).json()
    assert voted["has_voted"] is True and voted["can_vote"] is False

    again = await _vote(client, alice_h, poll, "No")
    assert again.status_code == 409
    assert _counts(await _get(client, staff, poll)) == {"Yes": 1, "No": 0, "Maybe": 0}

    # Anonymous votes can't be undone, whatever the creator asks.
    anon = await _poll(client, staff, mode="anonymous", allow_vote_change=True)
    assert anon["allow_vote_change"] is False


async def test_choices_are_bounded_by_max_choices(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    poll = await _poll(client, staff, max_choices=2)

    assert (await _vote(client, member, poll, "Yes", "No", "Maybe")).status_code == 422
    assert (await _vote(client, member, poll, "Yes", "No")).status_code == 200
    other = await _poll(client, staff)
    resp = await client.post(
        f"/poll/{poll['id']}/vote",
        json={"option_ids": [other["options"][0]["id"]]},
        headers=member,
    )
    assert resp.status_code == 422


async def test_hidden_polls_show_counts_but_no_names_even_to_admins(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, admin = await _user(client, db_session, "admin")
    _, member = await _user(client, db_session)
    poll = await _poll(client, staff, mode="hidden", results_visibility="always")
    await _vote(client, member, poll, "Yes")

    for viewer in (admin, member, staff):
        seen = await _get(client, viewer, poll)
        assert _counts(seen)["Yes"] == 1
        assert all(o["voters"] is None for o in seen["options"])


async def test_after_close_results_wait_for_closing_except_for_managers(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    poll = await _poll(client, staff, results_visibility="after_close")
    await _vote(client, member, poll, "No")

    assert (await _get(client, member, poll))["results_visible"] is False
    assert (
        _counts(await _get(client, staff, poll))["No"] == 1
    )  # managers see live counts
    assert (
        await client.post(f"/poll/{poll['id']}/close", headers=member)
    ).status_code == 403
    closed = (await client.post(f"/poll/{poll['id']}/close", headers=staff)).json()
    assert closed["is_open"] is False
    assert _counts(await _get(client, member, poll))["No"] == 1
    assert (await _vote(client, member, poll, "Yes")).status_code == 409
    assert (
        await client.post(f"/poll/{poll['id']}/close", headers=staff)
    ).status_code == 409


# --- anonymous ---


async def test_anonymous_votes_are_final_unlinked_and_hidden_until_closing(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    voters = [await _user(client, db_session) for _ in range(3)]
    poll = await _poll(client, staff, mode="anonymous", results_visibility="always")
    assert poll["results_visibility"] == "after_close"

    for (_, h), choice in zip(voters, ("Yes", "Yes", "No")):
        assert (await _vote(client, h, poll, choice)).status_code == 200
    again = await _vote(client, voters[0][1], poll, "No")
    assert again.status_code == 409

    mine = await _get(client, voters[0][1], poll)
    assert (
        mine["has_voted"] is True
        and mine["my_votes"] == []
        and mine["can_vote"] is False
    )
    assert mine["results_visible"] is False and _counts(mine)["Yes"] is None
    creator_view = await _get(client, staff, poll)
    assert (
        creator_view["results_visible"] is False and creator_view["voters_count"] == 3
    )
    # Nothing links a person to an option.
    assert (
        await db_session.scalar(
            select(func.count()).where(PollVote.poll_id == poll["id"])
        )
        == 0
    )

    await client.post(f"/poll/{poll['id']}/close", headers=staff)
    closed = await _get(client, voters[1][1], poll)
    assert _counts(closed) == {"Yes": 2, "No": 1, "Maybe": 0}
    assert closed["too_few_voters"] is False


async def test_an_anonymous_poll_with_too_few_voters_withholds_its_counts(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    poll = await _poll(client, staff, mode="anonymous")
    await _vote(client, member, poll, "Yes")
    await client.post(f"/poll/{poll['id']}/close", headers=staff)

    seen = await _get(client, member, poll)
    assert seen["too_few_voters"] is True and _counts(seen)["Yes"] is None


# --- audience ---


async def test_role_polls_are_for_that_role_checked_at_vote_time(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    comm, comm_h = await _user(client, db_session, "communication")
    _, member = await _user(client, db_session)
    poll = await _poll(
        client, staff, audience="roles", audience_roles=["communication"]
    )

    assert (await client.get(f"/poll/{poll['id']}", headers=member)).status_code == 404
    assert poll["id"] not in [
        p["id"]
        for p in (await client.get("/poll/?limit=200", headers=member)).json()["items"]
    ]
    creator_view = await _get(client, staff, poll)
    assert (
        creator_view["can_vote"] is False
    )  # the creator sees it, but isn't in the audience
    assert (await _vote(client, staff, poll, "Yes")).status_code == 403

    user = (
        await db_session.execute(select(User).where(User.id == comm["id"]))
    ).scalar_one()
    await db_session.refresh(user, ["roles"])
    user.roles = [r for r in user.roles if r.name != "communication"]
    await db_session.commit()
    assert (
        await client.post(
            f"/poll/{poll['id']}/vote",
            json={"option_ids": [poll["options"][0]["id"]]},
            headers=comm_h,
        )
    ).status_code == 404


async def test_status_filters_open_and_closed(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    open_poll = await _poll(client, staff)
    closed_poll = await _poll(client, staff)
    await client.post(f"/poll/{closed_poll['id']}/close", headers=staff)

    opened = [
        p["id"]
        for p in (
            await client.get("/poll/?status=open&limit=200", headers=staff)
        ).json()["items"]
    ]
    closed = [
        p["id"]
        for p in (
            await client.get("/poll/?status=closed&limit=200", headers=staff)
        ).json()["items"]
    ]
    assert open_poll["id"] in opened and open_poll["id"] not in closed
    assert closed_poll["id"] in closed and closed_poll["id"] not in opened


# --- editing ---


async def test_polls_are_edited_only_before_the_first_vote(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, comm = await _user(client, db_session, "communication")
    _, member = await _user(client, db_session)
    poll = await _poll(client, staff)

    edited = await client.put(
        f"/poll/{poll['id']}",
        json={"question": "Better?", "options": ["A", "B"], "mode": "anonymous"},
        headers=comm,
    )
    assert edited.status_code == 200, edited.text
    assert [o["label"] for o in edited.json()["options"]] == ["A", "B"]
    edited = edited.json()
    assert (await _vote(client, member, edited, "A")).status_code == 200
    again = await client.put(
        f"/poll/{poll['id']}",
        json={"question": "x", "options": ["a", "b"]},
        headers=staff,
    )
    assert again.status_code == 409
    assert (
        await client.put(
            f"/poll/{poll['id']}",
            json={"question": "x", "options": ["a", "b"]},
            headers=member,
        )
    ).status_code == 403


# --- closing on time ---


async def test_polls_close_on_their_date(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    soon = datetime.now(timezone.utc) + timedelta(minutes=5)
    poll = await _poll(
        client, staff, closes_at=soon.isoformat(), results_visibility="after_close"
    )
    await _vote(client, member, poll, "Yes")

    assert (
        await polls_mod.close_due_polls(db_session, now=utcnow() + timedelta(minutes=6))
        >= 1
    )
    row = await db_session.get(Poll, poll["id"])
    assert row.closed_at is not None and row.voters_count == 1
    assert _counts(await _get(client, member, poll))["Yes"] == 1


async def test_polls_without_a_date_close_after_a_year(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    poll = await _poll(client, staff)
    await polls_mod.close_due_polls(db_session, now=utcnow() + timedelta(days=366))
    assert (await db_session.get(Poll, poll["id"])).closed_at is not None


# --- real time ---


async def test_votes_publish_an_invalidation_except_in_anonymous_polls(
    client, db_session, monkeypatch
):
    sent = []

    async def fake_publish(channel, event, payload):
        sent.append((channel, event))
        return 1

    monkeypatch.setattr(polls_mod, "publish", fake_publish)
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    public = await _poll(client, staff)
    anonymous = await _poll(client, staff, mode="anonymous")

    await _vote(client, member, public, "Yes")
    await _vote(client, member, anonymous, "Yes")
    assert sent == [(f"poll:{public['id']}", "poll.updated")]
    await client.post(f"/poll/{anonymous['id']}/close", headers=staff)
    assert sent[-1] == (f"poll:{anonymous['id']}", "poll.closed")


async def test_only_the_audience_follows_a_polls_topic(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    member, _ = await _user(client, db_session)
    poll = await _poll(client, staff, audience="roles", audience_roles=["staff"])
    user = (
        await db_session.execute(select(User).where(User.id == member["id"]))
    ).scalar_one()
    await db_session.refresh(user, ["roles"])
    assert not await may_listen(db_session, user, f"poll:{poll['id']}")
    open_poll = await _poll(client, staff)
    assert await may_listen(db_session, user, f"poll:{open_poll['id']}")


# --- retention, export, erasure ---


async def test_votes_are_purged_after_closing_and_results_stay(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    public = await _poll(client, staff)
    anonymous = await _poll(client, staff, mode="anonymous")
    await _vote(client, member, public, "No")
    await _vote(client, member, anonymous, "No")
    for p in (public, anonymous):
        await client.post(f"/poll/{p['id']}/close", headers=staff)

    assert (
        await polls_mod.purge_poll_votes(
            db_session, 365, now=utcnow() + timedelta(days=364)
        )
        == 0
    )
    while await polls_mod.purge_poll_votes(
        db_session, 365, now=utcnow() + timedelta(days=366)
    ):
        pass

    for p in (public, anonymous):
        for model in (PollVote, PollParticipation):
            assert (
                await db_session.scalar(
                    select(func.count()).where(model.poll_id == p["id"])
                )
                == 0
            )
        row = await db_session.get(Poll, p["id"])
        await db_session.refresh(row)
        assert row.creator_id is None
    assert _counts(await _get(client, staff, public))["No"] == 1


async def test_the_export_has_choices_but_only_participation_for_anonymous(
    client, db_session
):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    public = await _poll(client, staff, question="Public?")
    anonymous = await _poll(client, staff, question="Secret?", mode="anonymous")
    await _vote(client, member, public, "Yes")
    await _vote(client, member, anonymous, "No")

    polls = (await client.get("/user/me/export", headers=member)).json()["polls"]

    assert [(v["question"], v["choices"]) for v in polls["votes"]] == [
        ("Public?", ["Yes"])
    ]
    assert polls["anonymous_participations"] == [
        {"poll_id": anonymous["id"], "question": "Secret?"}
    ]
    created = (await client.get("/user/me/export", headers=staff)).json()["polls"][
        "created"
    ]
    assert {c["question"] for c in created} >= {"Public?", "Secret?"}


async def test_erasure_recounts_open_polls_and_keeps_closed_results(client, db_session):
    leaving, leaving_h = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    _, other_staff = await _user(client, db_session, "staff")
    open_poll = await _poll(client, other_staff)
    closed_poll = await _poll(client, other_staff)
    mine = await _poll(client, leaving_h)
    for p in (open_poll, closed_poll):
        await _vote(client, leaving_h, p, "Yes")
        await _vote(client, member, p, "Yes")
    await client.post(f"/poll/{closed_poll['id']}/close", headers=other_staff)

    assert (await client.delete("/user/me", headers=leaving_h)).status_code == 204

    assert _counts(await _get(client, other_staff, open_poll))["Yes"] == 1
    assert _counts(await _get(client, other_staff, closed_poll))["Yes"] == 2
    assert (await _get(client, other_staff, mine))["creator"] is None
    left = await db_session.scalar(
        select(func.count()).where(PollVote.user_id == leaving["id"])
    )
    assert left == 0


async def test_deleting_a_poll_removes_everything(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    _, member = await _user(client, db_session)
    poll = await _poll(client, staff, mode="anonymous")
    await _vote(client, member, poll, "Yes")
    assert (
        await client.delete(f"/poll/{poll['id']}", headers=member)
    ).status_code == 403
    assert (
        await client.delete(f"/poll/{poll['id']}", headers=staff)
    ).status_code == 204
    assert (await client.get(f"/poll/{poll['id']}", headers=staff)).status_code == 404
    ids = [o["id"] for o in poll["options"]]
    assert (
        await db_session.scalar(
            select(func.count()).where(PollOptionCount.option_id.in_(ids))
        )
        == 0
    )


# --- the binary log check ---


async def test_startup_warns_when_mariadb_records_statements(caplog):
    class FakeResult:
        def one(self):
            return (1, 0)

    class FakeSession:
        bind = SimpleNamespace(dialect=SimpleNamespace(name="mysql"))

        async def execute(self, _):
            return FakeResult()

    with caplog.at_level(logging.ERROR):
        await polls_mod.warn_if_query_logs_on(FakeSession())
    assert "NOT anonymous" in caplog.text


async def test_a_notification_row_per_audience_member(client, db_session):
    _, staff = await _user(client, db_session, "staff")
    target, _ = await _user(client, db_session, "communication")
    poll = await _poll(
        client,
        staff,
        question="Comm only?",
        audience="roles",
        audience_roles=["communication"],
    )
    rows = (
        (
            await db_session.execute(
                select(Notification.user_id).where(
                    Notification.message.contains("Comm only?")
                )
            )
        )
        .scalars()
        .all()
    )
    assert target["id"] in rows and poll["creator"]["id"] not in rows
