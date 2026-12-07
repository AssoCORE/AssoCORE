"""E1: event staff, registrants for organisers, private attendance, retention, the member directory."""

import itertools
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core import worker as worker_mod
from app.core.worker import Worker, utcnow
from app.db.models import Event, EventStats, Notification, Setting, event_attendances, event_registrations
from app.routes.events import purge_event_attendance
from tests.test_roles import _admin, _auth, _grant, _register_and_login

_n = itertools.count()


async def _event(client, tokens, **overrides) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=7)
    body = {
        "title": f"Event {next(_n)}",
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(hours=2)).isoformat(),
        "registrations_limits": 10,
        **overrides,
    }
    resp = await client.post("/event/", json=body, headers=_auth(tokens))
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _staff_user(client, db_session, prefix="e1staff"):
    user, tokens = await _register_and_login(client, prefix)
    await _grant(db_session, user["id"], "staff")
    return user, tokens


# --- what every member sees ---


async def test_members_see_counts_and_their_own_status_not_people(client, db_session):
    _, staff = await _staff_user(client, db_session)
    event = await _event(client, staff)
    alice, alice_t = await _register_and_login(client, "alice")
    _, bob_t = await _register_and_login(client, "bob")
    await client.post(f"/event/{event['id']}/register", headers=_auth(alice_t))
    await client.post(f"/event/{event['id']}/checkin/{alice['id']}", headers=_auth(staff))

    seen_by_bob = (await client.get(f"/event/{event['id']}", headers=_auth(bob_t))).json()
    seen_by_alice = (await client.get(f"/event/{event['id']}", headers=_auth(alice_t))).json()

    for field in ("registered_user_ids", "attendee_ids", "staff_ids"):
        assert field not in seen_by_bob
    assert (seen_by_bob["registered_count"], seen_by_bob["attended_count"]) == (1, 1)
    assert (seen_by_bob["is_registered"], seen_by_bob["is_attending"]) == (False, False)
    assert (seen_by_alice["is_registered"], seen_by_alice["is_attending"]) == (True, True)
    listed = (await client.get("/event/", headers=_auth(alice_t))).json()["items"]
    assert next(e for e in listed if e["id"] == event["id"])["is_registered"] is True


# --- event staff ---


async def test_the_creator_assigns_staff_who_see_it_and_are_told(client, db_session):
    _, creator = await _staff_user(client, db_session, "creator")
    event = await _event(client, creator)
    helper, helper_t = await _register_and_login(client, "helper")

    resp = await client.post(f"/event/{event['id']}/staff/{helper['id']}", headers=_auth(creator))

    assert resp.status_code == 200, resp.text
    assert [c["id"] for c in resp.json()["staff"]] == [helper["id"]]
    card = resp.json()["staff"][0]
    assert set(card) == {"id", "firstname", "name", "username"}  # no email, no phone
    mine = (await client.get(f"/event/{event['id']}", headers=_auth(helper_t))).json()
    assert mine["is_event_staff"] is True
    told = (
        await db_session.execute(
            select(Notification.message).where(Notification.user_id == helper["id"])
        )
    ).scalars().all()
    assert any(event["title"] in m for m in told)

    again = await client.post(f"/event/{event['id']}/staff/{helper['id']}", headers=_auth(creator))
    assert again.status_code == 409
    removed = await client.delete(f"/event/{event['id']}/staff/{helper['id']}", headers=_auth(creator))
    assert removed.status_code == 200
    assert removed.json()["staff"] == []
    gone = await client.delete(f"/event/{event['id']}/staff/{helper['id']}", headers=_auth(creator))
    assert gone.status_code == 404


async def test_members_and_event_staff_cannot_assign_staff(client, db_session):
    _, creator = await _staff_user(client, db_session, "creator2")
    event = await _event(client, creator)
    helper, helper_t = await _register_and_login(client, "helper2")
    other, other_t = await _register_and_login(client, "other2")
    await client.post(f"/event/{event['id']}/staff/{helper['id']}", headers=_auth(creator))

    for tokens in (other_t, helper_t):
        resp = await client.post(f"/event/{event['id']}/staff/{other['id']}", headers=_auth(tokens))
        assert resp.status_code == 403
    missing = await client.post(f"/event/{event['id']}/staff/999999", headers=_auth(creator))
    assert missing.status_code == 404


# --- registrants and check-in: organisers only ---


async def test_event_staff_see_registrants_and_check_people_in(client, db_session):
    _, creator = await _staff_user(client, db_session, "creator3")
    event = await _event(client, creator)
    helper, helper_t = await _register_and_login(client, "helper3")
    await client.post(f"/event/{event['id']}/staff/{helper['id']}", headers=_auth(creator))
    people = [await _register_and_login(client, f"guest{i}") for i in range(3)]
    for _, t in people:
        await client.post(f"/event/{event['id']}/register", headers=_auth(t))

    # A member assigned as event staff (no staff role) checks someone in.
    first = people[0][0]
    checkin = await client.post(f"/event/{event['id']}/checkin/{first['id']}", headers=_auth(helper_t))
    assert checkin.status_code == 204

    page = (await client.get(f"/event/{event['id']}/registrants", headers=_auth(helper_t))).json()
    assert page["total"] == 3
    item = next(i for i in page["items"] if i["id"] == first["id"])
    assert set(item) == {"id", "firstname", "name", "username", "checked_in"}
    assert item["checked_in"] is True

    done = (await client.get(f"/event/{event['id']}/registrants?checked_in=true", headers=_auth(helper_t))).json()
    assert [i["id"] for i in done["items"]] == [first["id"]]
    todo = (await client.get(f"/event/{event['id']}/registrants?checked_in=false", headers=_auth(helper_t))).json()
    assert todo["total"] == 2
    found = (
        await client.get(f"/event/{event['id']}/registrants?q={people[1][0]['username']}", headers=_auth(helper_t))
    ).json()
    assert [i["id"] for i in found["items"]] == [people[1][0]["id"]]


async def test_registrants_are_hidden_from_other_members(client, db_session):
    _, creator = await _staff_user(client, db_session, "creator4")
    event = await _event(client, creator)
    member, member_t = await _register_and_login(client, "curious")
    await client.post(f"/event/{event['id']}/register", headers=_auth(member_t))

    for path in ("registrants", "registrants.csv"):
        assert (await client.get(f"/event/{event['id']}/{path}", headers=_auth(member_t))).status_code == 403
    assert (await client.post(f"/event/{event['id']}/checkin/{member['id']}", headers=_auth(member_t))).status_code == 403
    assert (await client.get("/event/999999/registrants", headers=_auth(member_t))).status_code == 404


async def test_the_csv_sheet_has_names_but_no_contact_details(client, db_session):
    _, creator = await _staff_user(client, db_session, "creator5")
    event = await _event(client, creator)
    sneaky, sneaky_t = await _register_and_login(client, "sneaky")
    # A name that would run as a spreadsheet formula.
    await client.put("/user/me", json={"firstname": "=HYPERLINK(1)"}, headers=_auth(sneaky_t))
    await client.post(f"/event/{event['id']}/register", headers=_auth(sneaky_t))

    resp = await client.get(f"/event/{event['id']}/registrants.csv", headers=_auth(creator))

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    lines = resp.text.strip().splitlines()
    assert lines[0] == "firstname,name,username,checked_in"
    assert "@" not in resp.text  # no email
    assert lines[1].startswith("'=HYPERLINK(1)")
    assert lines[1].endswith(",no")


# --- retention ---


async def test_old_events_keep_only_their_counts(client, db_session):
    _, creator = await _staff_user(client, db_session, "creator6")
    event = await _event(client, creator)
    guest, guest_t = await _register_and_login(client, "oldguest")
    await client.post(f"/event/{event['id']}/register", headers=_auth(guest_t))
    await client.post(f"/event/{event['id']}/checkin/{guest['id']}", headers=_auth(creator))
    row = await db_session.get(Event, event["id"])
    row.start_date = utcnow() - timedelta(days=30 * 24 + 3)
    row.end_date = utcnow() - timedelta(days=30 * 24 + 2)
    await db_session.commit()

    assert await purge_event_attendance(db_session, months=24) >= 1

    for table in (event_registrations, event_attendances):
        count = await db_session.scalar(select(func.count()).where(table.c.event_id == event["id"]))
        assert count == 0
    stats = await db_session.get(EventStats, event["id"])
    assert (stats.registered, stats.attended) == (1, 1)
    db_session.expunge_all()
    seen = (await client.get(f"/event/{event['id']}", headers=_auth(guest_t))).json()
    assert (seen["registered_count"], seen["attended_count"]) == (1, 1)
    assert seen["is_registered"] is False
    # Nothing left to purge for it.
    assert await purge_event_attendance(db_session, months=24) == 0


async def test_the_daily_purge_reads_its_setting(client, db_session):
    _, creator = await _staff_user(client, db_session, "creator7")
    event = await _event(client, creator)
    _, guest_t = await _register_and_login(client, "recentguest")
    await client.post(f"/event/{event['id']}/register", headers=_auth(guest_t))
    row = await db_session.get(Event, event["id"])
    row.start_date = utcnow() - timedelta(days=46)
    row.end_date = utcnow() - timedelta(days=45)
    db_session.add(Setting(key="event_retention_months", value=1))
    await db_session.commit()

    @asynccontextmanager
    async def factory():
        yield db_session

    poller = replace(worker_mod._pollers["purge_event_attendance"], idle_since=None)
    assert poller.every == timedelta(days=1)
    try:
        await Worker(factory, pollers={"p": poller}).run_once()
        assert await db_session.get(EventStats, event["id"]) is not None
    finally:
        await db_session.delete(await db_session.get(Setting, "event_retention_months"))
        await db_session.commit()


# --- the member directory ---


async def test_the_directory_shows_cards_to_members(client, db_session):
    target, _ = await _register_and_login(client, "findme")
    _, tokens = await _register_and_login(client, "seeker")

    resp = await client.get(f"/directory/?q={target['username']}", headers=_auth(tokens))

    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    [card] = resp.json()["items"]
    assert card == {
        "id": target["id"], "firstname": target["firstname"],
        "name": target["name"], "username": target["username"],
    }
    assert (await client.get("/directory/")).status_code in (401, 403)
    # The full user list stays admin-only.
    assert (await client.get("/user/", headers=_auth(tokens))).status_code == 403
    _, admin = await _admin(client, db_session, "dir_admin")
    assert (await client.get("/user/", headers=_auth(admin))).status_code == 200
