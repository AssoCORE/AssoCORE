"""Events without a registration limit, and event photos."""

import io

import pytest
from PIL import Image

from app.core import app_files
from tests.test_events_e1 import _event, _staff_user
from tests.test_roles import _auth, _register_and_login


@pytest.fixture
def files(monkeypatch):
    """The admin Nextcloud as a dict: path → bytes."""
    store: dict[str, bytes] = {}

    async def put(path, data):
        store[path] = data

    async def get(path):
        return store[path]

    async def remove(path):
        store.pop(path, None)

    for name, fn in (("put", put), ("get", get), ("remove", remove)):
        monkeypatch.setattr(app_files, name, fn)
    return store


def _jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (8, 8), "red")
    exif = Image.Exif()
    exif[0x8825] = {2: (48.0, 51.0, 24.0), 1: "N"}
    raw = io.BytesIO()
    img.save(raw, "JPEG", exif=exif)
    return raw.getvalue()


# --- no limit ---


async def test_an_event_without_a_limit_never_fills(client, db_session):
    _, staff = await _staff_user(client, db_session, "nolimit")
    event = await _event(client, staff, registrations_limits=None)
    assert event["registrations_limits"] is None
    assert event["spots_left"] is None and event["is_full"] is False

    for i in range(3):
        _, t = await _register_and_login(client, f"nolimit{i}")
        resp = await client.post(f"/event/{event['id']}/register", headers=_auth(t))
        assert resp.status_code == 204, resp.text
    seen = (await client.get(f"/event/{event['id']}", headers=_auth(staff))).json()
    assert seen["registered_count"] == 3 and seen["is_full"] is False


async def test_editing_can_set_and_lift_the_limit(client, db_session):
    _, staff = await _staff_user(client, db_session, "limitedit")
    event = await _event(client, staff, description="Picnic")
    url = f"/event/{event['id']}"

    lifted = await client.put(url, json={"registrations_limits": None}, headers=_auth(staff))
    assert lifted.status_code == 200, lifted.text
    assert lifted.json()["registrations_limits"] is None
    # Fields left out stay as they were.
    assert lifted.json()["description"] == "Picnic"

    set_again = await client.put(url, json={"registrations_limits": 1}, headers=_auth(staff))
    assert set_again.json()["registrations_limits"] == 1
    # A required field sent as null is ignored rather than erased.
    kept = await client.put(url, json={"title": None}, headers=_auth(staff))
    assert kept.status_code == 200 and kept.json()["title"] == event["title"]


async def test_a_limit_must_be_positive(client, db_session):
    _, staff = await _staff_user(client, db_session, "limitzero")
    resp = await client.post(
        "/event/",
        json={
            "title": "Zero",
            "start_date": "2030-01-01T10:00:00",
            "end_date": "2030-01-01T12:00:00",
            "registrations_limits": 0,
        },
        headers=_auth(staff),
    )
    assert resp.status_code == 422


# --- photo ---


async def test_photo_is_stripped_served_to_members_and_replaced(client, db_session, files):
    _, staff = await _staff_user(client, db_session, "evphoto")
    _, member = await _register_and_login(client, "evphotomember")
    event = await _event(client, staff)
    assert event["photo_version"] is None
    url = f"/event/{event['id']}/photo"

    first = await client.post(
        url, files={"file": ("p.jpg", _jpeg_with_gps(), "image/jpeg")}, headers=_auth(staff)
    )
    assert first.status_code == 200, first.text
    version = first.json()["photo_version"]
    assert version

    got = await client.get(url, headers=_auth(member))
    assert got.status_code == 200
    assert got.headers["content-type"] == "image/webp"
    assert not Image.open(io.BytesIO(got.content)).getexif()

    second = await client.post(
        url, files={"file": ("q.jpg", _jpeg_with_gps(), "image/jpeg")}, headers=_auth(staff)
    )
    assert second.json()["photo_version"] != version
    # The old file goes with the replacement.
    assert len(files) == 1


async def test_only_organisers_set_a_photo(client, db_session, files):
    _, staff = await _staff_user(client, db_session, "evphotoorg")
    _, member = await _register_and_login(client, "evphotonope")
    event = await _event(client, staff)
    resp = await client.post(
        f"/event/{event['id']}/photo",
        files={"file": ("p.jpg", _jpeg_with_gps(), "image/jpeg")},
        headers=_auth(member),
    )
    assert resp.status_code == 403
    assert files == {}


async def test_removing_or_deleting_takes_the_file_away(client, db_session, files):
    _, staff = await _staff_user(client, db_session, "evphotodel")
    admin_user, admin = await _register_and_login(client, "evphotoadmin")
    from tests.test_roles import _grant

    await _grant(db_session, admin_user["id"], "admin")
    event = await _event(client, staff)
    url = f"/event/{event['id']}/photo"
    body = {"file": ("p.jpg", _jpeg_with_gps(), "image/jpeg")}

    await client.post(url, files=body, headers=_auth(staff))
    removed = await client.delete(url, headers=_auth(staff))
    assert removed.json()["photo_version"] is None and files == {}
    assert (await client.get(url, headers=_auth(staff))).status_code == 404

    await client.post(url, files=body, headers=_auth(staff))
    assert len(files) == 1
    assert (await client.delete(f"/event/{event['id']}", headers=_auth(admin))).status_code in (200, 204)
    assert files == {}


async def test_not_an_image_is_refused(client, db_session, files):
    _, staff = await _staff_user(client, db_session, "evphotobad")
    event = await _event(client, staff)
    resp = await client.post(
        f"/event/{event['id']}/photo",
        files={"file": ("p.jpg", b"not an image", "image/jpeg")},
        headers=_auth(staff),
    )
    assert resp.status_code == 422
