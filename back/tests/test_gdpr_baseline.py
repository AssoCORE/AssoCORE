"""P4 / #198: export, erasure and the Nextcloud account lifecycle."""

import itertools
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from nc_py_api._exceptions import NextcloudException
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core import nextcloud_jobs
from app.core.nextcloud import ASSOCORE_GROUP
from app.core.nextcloud_jobs import (
    SYNC,
    DELETE,
    PROVISION,
    UPDATE,
    reconcile_nextcloud,
    run_nextcloud_jobs,
)
from app.core.worker import FAILED, PENDING, utcnow
from app.db.models import (
    Event,
    NextcloudAccount,
    NextcloudJob,
    Notification,
    Role,
    User,
)
from tests.helpers import register

_counter = itertools.count(1)


async def _register(client, prefix="gdpr") -> tuple[dict, dict, dict]:
    n = next(_counter)
    payload = {
        "name": "Baseline",
        "firstname": "Test",
        "username": f"{prefix}_{n}",
        "password": "Test@1234!",
        "mail": f"{prefix}_{n}@example.com",
    }
    resp = await register(client, payload)
    assert resp.status_code == 201, resp.text
    tokens = (
        await client.post(
            "/user/login",
            json={"username": payload["username"], "password": payload["password"]},
        )
    ).json()
    return resp.json(), {"Authorization": f"Bearer {tokens['access_token']}"}, payload


async def _grant(db_session, user_id: int, role: str) -> None:
    user = (
        await db_session.execute(
            select(User).options(selectinload(User.roles)).where(User.id == user_id)
        )
    ).scalar_one()
    user.roles.append(
        (await db_session.execute(select(Role).where(Role.name == role))).scalar_one()
    )
    await db_session.commit()


async def _jobs(db_session, **where) -> list[NextcloudJob]:
    db_session.expire_all()
    stmt = select(NextcloudJob)
    for key, value in where.items():
        stmt = stmt.where(getattr(NextcloudJob, key) == value)
    return list((await db_session.execute(stmt)).scalars())


def _event_body(title="Assembly") -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=3)
    return {
        "title": title,
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(hours=1)).isoformat(),
        "registrations_limits": 10,
    }


@pytest.fixture
def admin_nc():
    """The Nextcloud admin client the jobs use."""
    nc = MagicMock()
    nc.users.delete = AsyncMock()
    nc.users.edit = AsyncMock()
    # Accounts AssoCORE created are in its group (#374).
    nc.users.get_user = AsyncMock(return_value=SimpleNamespace(groups=[ASSOCORE_GROUP]))
    with patch("app.core.nextcloud_jobs.get_async_admin_nc", return_value=nc):
        yield nc


@pytest.fixture
async def no_jobs(db_session):
    """Start a job test from an empty queue."""
    for job in await _jobs(db_session):
        await db_session.delete(job)
    await db_session.commit()


# --- registration and profile ----------------------------------------------


async def test_registration_creates_the_nextcloud_account_row(client, db_session):
    user, _, payload = await _register(client)
    account = (
        await db_session.execute(
            select(NextcloudAccount).where(NextcloudAccount.user_id == user["id"])
        )
    ).scalar_one()
    assert account.nc_username == payload["username"]
    assert account.checked_at is not None  # provisioning succeeded (patched)


async def test_failed_provisioning_is_queued_for_retry(client, db_session):
    with patch("app.core.accounts.provision_nc_user", side_effect=OSError("down")):
        user, _, payload = await _register(client, "ncdown")
    jobs = await _jobs(db_session, user_id=user["id"])
    assert [(j.action, j.nc_username) for j in jobs] == [
        (PROVISION, payload["username"])
    ]


async def test_usernames_cant_be_changed(client):
    _, headers, payload = await _register(client)
    resp = await client.put(
        "/user/me", json={"username": "someone_else"}, headers=headers
    )
    assert resp.status_code == 422
    # Sending the current username alongside other fields is fine.
    resp = await client.put(
        "/user/me",
        json={"username": payload["username"], "firstname": "Renamed"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["username"] == payload["username"]


async def test_a_name_or_email_change_is_queued_for_nextcloud(client, db_session):
    user, headers, payload = await _register(client)
    await client.put("/user/me", json={"firstname": "New"}, headers=headers)
    await client.put("/user/me", json={"phone": "+33600000000"}, headers=headers)

    jobs = await _jobs(db_session, user_id=user["id"], action=UPDATE)
    assert len(jobs) == 1  # the phone isn't on Nextcloud: no second job
    assert jobs[0].nc_username == payload["username"]


# --- erasure ----------------------------------------------------------------


async def test_erasure_keeps_the_events_a_user_created(client, db_session):
    creator, creator_h, _ = await _register(client, "creator")
    await _grant(db_session, creator["id"], "staff")
    guest, guest_h, _ = await _register(client, "guest")
    event = (await client.post("/event/", json=_event_body(), headers=creator_h)).json()
    assert (
        await client.post(f"/event/{event['id']}/register", headers=guest_h)
    ).status_code == 204

    assert (await client.delete("/user/me", headers=creator_h)).status_code == 204

    db_session.expire_all()
    kept = (
        await db_session.execute(
            select(Event)
            .options(selectinload(Event.registered_users))
            .where(Event.id == event["id"])
        )
    ).scalar_one()
    assert kept.creator_id is None
    assert [u.id for u in kept.registered_users] == [guest["id"]]


async def test_erasure_removes_the_sender_from_others_notifications(client, db_session):
    sender, sender_h, _ = await _register(client, "sender")
    await _grant(db_session, sender["id"], "staff")
    recipient, _, _ = await _register(client, "recipient")
    sent = await client.post(
        "/user/notification/",
        json={"user_id": recipient["id"], "message": "Hi"},
        headers=sender_h,
    )
    assert sent.json()["from_id"] == sender["id"]

    await client.delete("/user/me", headers=sender_h)

    db_session.expire_all()
    note = await db_session.get(Notification, sent.json()["id"])
    assert note is not None  # the recipient's notification stays
    assert note.from_id is None


async def test_erasure_queues_the_nextcloud_deletion(client, db_session):
    user, headers, payload = await _register(client, "erased")
    await client.put("/user/me", json={"firstname": "Pending"}, headers=headers)

    assert (await client.delete("/user/me", headers=headers)).status_code == 204

    deletes = await _jobs(db_session, action=DELETE, nc_username=payload["username"])
    assert len(deletes) == 1
    assert deletes[0].user_id is None  # the job outlives the account
    # Jobs left for the account itself are dropped.
    assert await _jobs(db_session, user_id=user["id"]) == []


async def test_an_admin_erasure_queues_it_too(client, db_session):
    admin, admin_h, _ = await _register(client, "eraser")
    await _grant(db_session, admin["id"], "admin")
    _, _, payload = await _register(client, "erasedbyadmin")
    victim = (
        await db_session.execute(
            select(User).where(User.username == payload["username"])
        )
    ).scalar_one()

    assert (
        await client.delete(f"/user/{victim.id}", headers=admin_h)
    ).status_code == 204
    assert (
        len(await _jobs(db_session, action=DELETE, nc_username=payload["username"]))
        == 1
    )


# --- the job runner --------------------------------------------------------


async def _queue(db_session, **values) -> NextcloudJob:
    job = NextcloudJob(**values)
    db_session.add(job)
    await db_session.commit()
    return job


async def test_a_delete_job_deletes_and_leaves_no_trace(db_session, admin_nc, no_jobs):
    await _queue(db_session, action=DELETE, nc_username="gone_user")

    assert await run_nextcloud_jobs(db_session) == 1

    admin_nc.users.delete.assert_awaited_once_with("gone_user")
    assert await _jobs(db_session) == []  # the login isn't kept once deleted


async def test_an_already_deleted_nextcloud_account_counts_as_done(
    db_session, admin_nc, no_jobs
):
    admin_nc.users.delete.side_effect = NextcloudException(404, "not found")
    await _queue(db_session, action=DELETE, nc_username="already_gone")
    await run_nextcloud_jobs(db_session)
    assert await _jobs(db_session) == []


async def test_a_delete_job_never_deletes_an_account_assocore_didnt_create(
    db_session, admin_nc, no_jobs
):
    # Made in Nextcloud, or an admin's: not AssoCORE's to delete (#374).
    for groups in ([], [ASSOCORE_GROUP, "admin"]):
        admin_nc.users.get_user.return_value = SimpleNamespace(groups=groups)
        await _queue(db_session, action=DELETE, nc_username="someone_else")
        await run_nextcloud_jobs(db_session)
        admin_nc.users.delete.assert_not_awaited()
        assert await _jobs(db_session) == []


async def test_a_failing_job_is_retried_later(db_session, admin_nc, no_jobs):
    admin_nc.users.delete.side_effect = OSError("Nextcloud down")
    job = await _queue(db_session, action=DELETE, nc_username="retry_me")

    await run_nextcloud_jobs(db_session)

    (job,) = await _jobs(db_session)
    assert job.status == PENDING
    assert job.attempts == 1
    assert job.run_at > utcnow()  # backed off
    assert job.last_error.startswith("OSError")


async def test_a_job_failing_after_reading_the_database_is_retried(
    client, db_session, no_jobs
):
    # A provision job reads the user before calling Nextcloud, so the rollback
    # after its failure expires loaded objects: the runner must not touch them.
    user, _, payload = await _register(client, "provfail")
    # Registration queued the member's groups and quota (#250): not this test's job.
    for job in await _jobs(db_session):
        await db_session.delete(job)
    await db_session.commit()
    await _queue(
        db_session,
        action=PROVISION,
        nc_username=payload["username"],
        user_id=user["id"],
    )

    with patch(
        "app.core.nextcloud_jobs.ensure_nc_account",
        new_callable=AsyncMock,
        side_effect=TimeoutError(),
    ):
        assert await run_nextcloud_jobs(db_session) == 1

    (job,) = await _jobs(db_session, user_id=user["id"])
    assert (job.status, job.attempts) == (PENDING, 1)
    assert job.last_error.startswith("TimeoutError")


async def test_an_update_job_sends_the_current_name_and_email(
    client, db_session, admin_nc, no_jobs
):
    user, headers, payload = await _register(client, "upd")
    await client.put(
        "/user/me",
        json={"firstname": "Ada", "name": "Lovelace", "mail": "ada@example.com"},
        headers=headers,
    )

    await run_nextcloud_jobs(db_session)

    admin_nc.users.edit.assert_awaited_once_with(
        payload["username"], email="ada@example.com", displayname="Ada Lovelace"
    )
    assert await _jobs(db_session) == []


async def test_an_update_job_leaves_a_linked_account_alone(
    client, db_session, admin_nc, no_jobs
):
    user, headers, _ = await _register(client, "linked")
    account = (
        await db_session.execute(
            select(NextcloudAccount).where(NextcloudAccount.user_id == user["id"])
        )
    ).scalar_one()
    account.app_password_enc = "encrypted"
    await db_session.commit()
    await client.put("/user/me", json={"firstname": "Other"}, headers=headers)

    await run_nextcloud_jobs(db_session)

    admin_nc.users.edit.assert_not_awaited()
    assert await _jobs(db_session) == []


async def test_an_update_job_leaves_an_account_assocore_didnt_create_alone(
    client, db_session, admin_nc, no_jobs
):
    admin_nc.users.get_user.return_value = SimpleNamespace(groups=["staff"])
    _, headers, _ = await _register(client, "foreign")
    await client.put("/user/me", json={"firstname": "Other"}, headers=headers)

    await run_nextcloud_jobs(db_session)

    admin_nc.users.edit.assert_not_awaited()
    assert await _jobs(db_session) == []


async def test_reconcile_requeues_exhausted_jobs_and_fills_in_accounts(
    db_session, no_jobs
):
    await _queue(
        db_session, action=DELETE, nc_username="stuck", status=FAILED, attempts=12
    )
    orphan = User(
        name="O",
        firstname="O",
        username="no_nc_row",
        password="x",
        mail="no_nc_row@example.com",
    )
    db_session.add(orphan)
    await db_session.commit()
    orphan_id = orphan.id  # _jobs() expires the session; async can't reload lazily

    await reconcile_nextcloud(db_session)

    (stuck,) = await _jobs(db_session, nc_username="stuck")
    assert (stuck.status, stuck.attempts) == (PENDING, 0)
    row = (
        await db_session.execute(
            select(NextcloudAccount).where(NextcloudAccount.user_id == orphan_id)
        )
    ).scalar_one()
    assert row.nc_username == "no_nc_row"
    # (The reconcile also queues everyone's groups-and-quota sync, #250.)
    assert [
        j.action for j in await _jobs(db_session, user_id=orphan_id) if j.action != SYNC
    ] == [PROVISION]

    # A second run finds nothing new to queue.
    queued = len(await _jobs(db_session, user_id=orphan_id))
    await reconcile_nextcloud(db_session)
    assert len(await _jobs(db_session, user_id=orphan_id)) == queued


async def test_both_pollers_are_registered():
    from app.core import worker

    assert "nextcloud_jobs" in worker._pollers
    assert worker._pollers["reconcile_nextcloud"].every == timedelta(days=1)


# --- export ----------------------------------------------------------------


async def test_the_export_covers_every_section(client, db_session):
    user, headers, payload = await _register(client, "full")
    await _grant(db_session, user["id"], "staff")
    await client.post(
        "/user/reminder/",
        json={"title": "Call", "date": "2030-01-01T09:00:00"},
        headers=headers,
    )
    event = (
        await client.post("/event/", json=_event_body("Picnic"), headers=headers)
    ).json()
    await client.post(f"/event/{event['id']}/register", headers=headers)

    body = (await client.get("/user/me/export", headers=headers)).json()

    assert {
        "profile",
        "notifications",
        "reminders",
        "events",
        "nextcloud",
    } <= body.keys()
    assert [r["title"] for r in body["reminders"]] == ["Call"]
    assert [e["title"] for e in body["events"]["created"]] == ["Picnic"]
    assert [e["title"] for e in body["events"]["registered"]] == ["Picnic"]
    # Registering for an event sends a confirmation notification.
    assert body["notifications"] and "from_id" not in body["notifications"][0]
    assert body["nextcloud"] == {
        "nc_username": payload["username"],
        "linked": False,
        "linked_at": None,
    }
    assert "password" not in str(body).lower().replace("password_reset", "")


async def test_admins_can_export_a_member(client, db_session):
    admin, admin_h, _ = await _register(client, "exporter")
    await _grant(db_session, admin["id"], "admin")
    member, member_h, payload = await _register(client, "exported")

    resp = await client.get(f"/user/{member['id']}/export", headers=admin_h)
    assert resp.status_code == 200
    assert resp.json()["profile"]["username"] == payload["username"]
    assert f"user-{member['id']}" in resp.headers["content-disposition"]

    assert (
        await client.get(f"/user/{admin['id']}/export", headers=member_h)
    ).status_code == 403
    assert (await client.get("/user/999999/export", headers=admin_h)).status_code == 404
