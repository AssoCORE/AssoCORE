"""Shared folders and personal space by role (#250).

Nextcloud is faked: `FakeTeamFolders` keeps the Team folders app's state in
memory, so a push is checked by what Nextcloud ends up holding, and a second push
by changing nothing."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from nc_py_api._exceptions import NextcloudException
from sqlalchemy import delete, select

from app.core import shared_folders as sf
from app.core.nextcloud_jobs import SYNC
from app.core.settings import AppSettings
from app.db.models import (
    NextcloudJob,
    Role,
    Setting,
    SharedFolder,
    SharedFolderRole,
)
from app.routes import storage
from tests.test_roles import _admin, _auth, _put_roles, _register_and_login


@pytest.fixture
def _no_nextcloud_sync():
    """Overrides conftest's: these tests call the real sync_member."""
    yield


@pytest_asyncio.fixture(autouse=True)
async def _clean(db_session):
    # The test database is shared: folders, jobs and settings would leak into
    # other tests.
    yield
    await db_session.rollback()
    for table in (SharedFolderRole, SharedFolder, NextcloudJob, Setting):
        await db_session.execute(delete(table))
    await db_session.commit()


class FakeTeamFolders:
    """The Team folders app's OCS routes, over an in-memory dict."""

    def __init__(self):
        self.folders: dict[int, dict] = {}
        self.groups: set[str] = set()
        self.writes = 0
        self.next_id = 1

    async def ocs(self, method, path, json=None):
        parts = path.removeprefix(sf.FOLDERS_API).strip("/").split("/")
        if method != "GET":
            self.writes += 1
        if parts == [""] and method == "GET":
            return {str(i): dict(f) for i, f in self.folders.items()} or []
        if parts == [""]:
            if any(
                f["mount_point"] == json["mountpoint"] for f in self.folders.values()
            ):
                raise NextcloudException(400, "Mount point already exists")
            folder = {
                "id": self.next_id,
                "mount_point": json["mountpoint"],
                "quota": -3,
                "acl": False,
                "groups": [],
                "manage": [],
            }
            self.folders[self.next_id] = folder
            self.next_id += 1
            return dict(folder)
        folder = self.folders.get(int(parts[0]))
        if folder is None:
            raise NextcloudException(404, "Not Found")
        rest = parts[1:]
        if method == "GET" and not rest:
            return dict(folder)
        if method == "DELETE" and not rest:
            del self.folders[folder["id"]]
        elif method == "PUT":
            folder["mount_point"] = json["mountPoint"]
        elif rest == ["quota"]:
            folder["quota"] = json["quota"]
        elif rest == ["acl"]:
            folder["acl"] = json["acl"]
        elif rest == ["groups"]:
            assert json["group"] in self.groups, "the group must exist first"
            folder["groups"] = {**(folder["groups"] or {}), json["group"]: 31}
        elif rest[0] == "groups" and method == "DELETE":
            folder["groups"].pop(rest[1])
        elif rest[0] == "groups":
            folder["groups"][rest[1]] = json["permissions"]
        elif rest == ["manageACL"]:
            ids = [m["id"] for m in folder["manage"] if m["id"] != json["mappingId"]]
            if json["manageAcl"]:
                ids.append(json["mappingId"])
            folder["manage"] = [{"type": "group", "id": i} for i in ids]
        return {"success": True}


@pytest.fixture
def nc():
    fake = FakeTeamFolders()
    client = MagicMock()
    client.ocs = fake.ocs

    async def create_group(name):
        fake.groups.add(name)

    client.users_groups.create = AsyncMock(side_effect=create_group)
    client.fake = fake
    with patch.object(sf, "get_async_admin_nc", return_value=client):
        yield client


async def _roles(db_session) -> dict[str, int]:
    return {r.name: r.id for r in (await db_session.execute(select(Role))).scalars()}


async def _folder(db_session, name="Bureau", quota=None, **grants) -> SharedFolder:
    roles = await _roles(db_session)
    folder = SharedFolder(
        name=name,
        quota_bytes=quota,
        roles=[
            SharedFolderRole(role_id=roles[r], permission=p) for r, p in grants.items()
        ],
    )
    db_session.add(folder)
    await db_session.commit()
    return await db_session.get(SharedFolder, folder.id)


# --- personal space ---


def test_the_largest_quota_among_the_roles_applies():
    settings = AppSettings()
    assert sf.quota_bytes(settings, ["member"]) == 0
    assert sf.quota_bytes(settings, ["member", "staff"]) == 2048 * sf.MB
    assert sf.quota_bytes(settings, ["custom"]) == 0
    assert sf.quota_bytes(settings, []) == 0


@pytest.mark.parametrize("owned", [True, False])
async def test_sync_member_applies_the_role_groups_and_quota(client, db_session, owned):
    user, _ = await _register_and_login(client, f"sf_sync_{owned}")
    admin_nc = MagicMock()
    admin_nc.users_groups.create = AsyncMock()
    admin_nc.users.get_user = AsyncMock(
        return_value=SimpleNamespace(
            groups=["assocore", "assocore-staff", "family"],
            quota={"quota": -3},
        )
    )
    admin_nc.users.add_to_group = AsyncMock()
    admin_nc.users.remove_from_group = AsyncMock()
    admin_nc.users.edit = AsyncMock()

    with (
        patch.object(sf, "get_async_admin_nc", return_value=admin_nc),
        patch.object(sf, "owns_account", AsyncMock(return_value=owned)),
    ):
        await sf.sync_member(db_session, user["id"], "login")

    if not owned:  # not AssoCORE's account (#374): untouched
        admin_nc.users.get_user.assert_not_awaited()
        return
    admin_nc.users.add_to_group.assert_awaited_once_with("login", "assocore-member")
    # Only AssoCORE's role groups go: "assocore" and others' groups stay.
    admin_nc.users.remove_from_group.assert_awaited_once_with("login", "assocore-staff")
    admin_nc.users.edit.assert_awaited_once_with("login", quota="0")


async def test_a_role_change_queues_a_sync(client, db_session):
    _, admin_tokens = await _admin(client, db_session, "sf_role_admin")
    member, _ = await _register_and_login(client, "sf_role_member")
    await db_session.execute(delete(NextcloudJob))
    await db_session.commit()

    resp = await _put_roles(client, admin_tokens, member["id"], ["staff"])

    assert resp.status_code == 200, resp.text
    jobs = (
        await db_session.execute(
            select(NextcloudJob.action).where(NextcloudJob.user_id == member["id"])
        )
    ).scalars()
    assert list(jobs) == [SYNC]


async def test_a_quota_setting_change_queues_everyones_sync(client, db_session):
    _, tokens = await _admin(client, db_session, "sf_quota_admin")
    await db_session.execute(delete(NextcloudJob))
    await db_session.commit()

    await client.put(
        "/settings/", json={"reminder_retention_days": 9}, headers=_auth(tokens)
    )
    count = select(NextcloudJob).where(NextcloudJob.action == SYNC)
    assert (await db_session.execute(count)).first() is None

    resp = await client.put(
        "/settings/", json={"nc_quota_member_mb": 100}, headers=_auth(tokens)
    )
    assert resp.status_code == 200, resp.text
    queued = len((await db_session.execute(count)).all())
    assert queued >= 1
    # Again: no duplicates while those are pending.
    await client.put(
        "/settings/", json={"nc_quota_member_mb": 200}, headers=_auth(tokens)
    )
    assert len((await db_session.execute(count)).all()) == queued


# --- pushing folders to Nextcloud ---


async def test_a_push_creates_the_folder_and_converges(db_session, nc):
    folder = await _folder(
        db_session, "Bureau", quota=10 * sf.MB, admin="manage", staff="read"
    )

    assert await sf.push_folder(db_session, folder) > 0

    state = nc.fake.folders[folder.nc_folder_id]
    assert state["mount_point"] == "Bureau"
    assert state["quota"] == 10 * sf.MB
    assert state["groups"] == {"assocore-admin": 15, "assocore-staff": 1}
    assert state["acl"] is True
    assert [m["id"] for m in state["manage"]] == ["assocore-admin"]
    writes = nc.fake.writes
    assert await sf.push_folder(db_session, folder) == 0
    assert nc.fake.writes == writes


async def test_a_push_repairs_drift(db_session, nc):
    folder = await _folder(db_session, "Staff", staff="write")
    await sf.push_folder(db_session, folder)
    state = nc.fake.folders[folder.nc_folder_id]
    # Changed in Nextcloud by hand:
    state.update(mount_point="Renamed", quota=5)
    state["groups"]["assocore-staff"] = 31  # with share
    nc.fake.groups.add("intruders")
    state["groups"]["intruders"] = 1

    await sf.push_folder(db_session, folder)

    assert state["mount_point"] == "Staff"
    assert state["quota"] == sf.NO_QUOTA
    assert state["groups"] == {"assocore-staff": 15}


async def test_a_folder_deleted_in_nextcloud_is_created_again(db_session, nc):
    folder = await _folder(db_session, "Tous", member="read")
    await sf.push_folder(db_session, folder)
    old = folder.nc_folder_id
    del nc.fake.folders[old]

    await sf.push_folder(db_session, folder)

    assert folder.nc_folder_id != old
    assert nc.fake.folders[folder.nc_folder_id]["groups"] == {"assocore-member": 1}


async def test_the_poller_raises_when_nextcloud_is_down(db_session):
    # Raising is what makes the worker retry it within seconds (#413).
    await _folder(db_session, "Tous", member="read")
    down = MagicMock()
    down.ocs = AsyncMock(side_effect=ConnectionError())

    with patch.object(sf, "get_async_admin_nc", return_value=down):
        with pytest.raises(ConnectionError):
            await sf.sync_shared_folders(db_session)

    folder = (await db_session.execute(select(SharedFolder))).scalar_one()
    assert folder.nc_folder_id is None  # the retry creates it


async def test_a_failing_folder_does_not_hold_up_the_others(db_session, nc):
    await _folder(db_session, "Tous", member="read")
    await _folder(db_session, "Staff", staff="write")
    real_push = sf.push_folder

    async def push(session, folder):
        if folder.name == "Tous":
            raise ConnectionError()
        return await real_push(session, folder)

    with patch.object(sf, "push_folder", push):
        with pytest.raises(ConnectionError):
            await sf.sync_shared_folders(db_session)

    folders = (await db_session.execute(select(SharedFolder))).scalars().all()
    created = {f.name: f.nc_folder_id is not None for f in folders}
    assert created == {"Tous": False, "Staff": True}  # Staff's push is committed


async def test_seeding_only_fills_an_empty_table(db_session):
    await sf.seed_shared_folders(db_session)
    folders = (await db_session.execute(select(SharedFolder))).scalars().all()
    grants = {f.name: {g.role.name: g.permission for g in f.roles} for f in folders}
    assert grants == {
        "Tous": {"member": "read", "staff": "write"},
        "Staff": {"staff": "write"},
        "Bureau": {"admin": "write"},
    }

    await sf.seed_shared_folders(db_session)
    assert len((await db_session.execute(select(SharedFolder))).all()) == 3


# --- administration ---


async def test_admins_manage_shared_folders(client, db_session, nc):
    _, tokens = await _admin(client, db_session, "sf_admin")
    headers = _auth(tokens)

    created = await client.post(
        "/storage/shared-folders/",
        json={"name": " Projets ", "roles": [{"role": "staff", "permission": "write"}]},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["name"], body["in_nextcloud"]) == ("Projets", True)
    nc_id = (await db_session.get(SharedFolder, body["id"])).nc_folder_id
    assert nc.fake.folders[nc_id]["groups"] == {"assocore-staff": 15}

    changed = await client.put(
        f"/storage/shared-folders/{body['id']}",
        json={
            "name": "Projets 2026",
            "quota_bytes": 1000,
            "roles": [
                {"role": "staff", "permission": "read"},
                {"role": "member", "permission": "read"},
            ],
        },
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert nc.fake.folders[nc_id] | {"groups": None, "manage": None} == {
        "id": nc_id,
        "mount_point": "Projets 2026",
        "quota": 1000,
        "acl": False,
        "groups": None,
        "manage": None,
    }
    assert nc.fake.folders[nc_id]["groups"] == {
        "assocore-staff": 1,
        "assocore-member": 1,
    }

    listed = await client.get("/storage/shared-folders/", headers=headers)
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["roles"] == [
        {"role": "member", "permission": "read"},
        {"role": "staff", "permission": "read"},
    ]

    deleted = await client.delete(
        f"/storage/shared-folders/{body['id']}", headers=headers
    )
    assert deleted.status_code == 204
    assert nc_id not in nc.fake.folders
    assert await db_session.get(SharedFolder, body["id"]) is None


async def test_a_folder_is_created_while_nextcloud_is_down(client, db_session):
    _, tokens = await _admin(client, db_session, "sf_admin_down")
    down = MagicMock()
    down.ocs = AsyncMock(side_effect=ConnectionError())

    with patch.object(sf, "get_async_admin_nc", return_value=down):
        resp = await client.post(
            "/storage/shared-folders/", json={"name": "Later"}, headers=_auth(tokens)
        )

    assert resp.status_code == 201, resp.text
    assert resp.json()["in_nextcloud"] is False


async def test_deleting_needs_nextcloud(client, db_session, nc):
    _, tokens = await _admin(client, db_session, "sf_admin_del")
    folder = await _folder(db_session, "Keep", staff="write")
    await sf.push_folder(db_session, folder)
    await db_session.commit()

    with patch.object(nc, "ocs", AsyncMock(side_effect=ConnectionError())):
        resp = await client.delete(
            f"/storage/shared-folders/{folder.id}", headers=_auth(tokens)
        )

    assert resp.status_code == 503
    assert folder.nc_folder_id in nc.fake.folders
    assert await db_session.get(SharedFolder, folder.id) is not None


@pytest.mark.parametrize(
    "body,code",
    [
        ({"name": "a/b"}, 422),
        ({"name": ".."}, 422),
        ({"name": "X", "roles": [{"role": "nobody", "permission": "read"}]}, 422),
        ({"name": "X", "roles": [{"role": "staff", "permission": "own"}]}, 422),
        (
            {
                "name": "X",
                "roles": [
                    {"role": "staff", "permission": "read"},
                    {"role": "staff", "permission": "write"},
                ],
            },
            422,
        ),
        ({"name": "X", "quota_bytes": -1}, 422),
    ],
)
async def test_invalid_folders_are_refused(client, db_session, nc, body, code):
    _, tokens = await _admin(client, db_session, "sf_admin_bad")

    resp = await client.post(
        "/storage/shared-folders/", json=body, headers=_auth(tokens)
    )

    assert resp.status_code == code, resp.text
    assert (await db_session.execute(select(SharedFolder))).first() is None


async def test_names_are_unique(client, db_session, nc):
    _, tokens = await _admin(client, db_session, "sf_admin_dup")
    await _folder(db_session, "Bureau")

    resp = await client.post(
        "/storage/shared-folders/", json={"name": "Bureau"}, headers=_auth(tokens)
    )

    assert resp.status_code == 409


async def test_members_cant_manage_shared_folders(client, db_session):
    _, tokens = await _register_and_login(client, "sf_member")
    headers = _auth(tokens)

    assert (
        await client.get("/storage/shared-folders/", headers=headers)
    ).status_code == 403
    assert (
        await client.post(
            "/storage/shared-folders/", json={"name": "Mine"}, headers=headers
        )
    ).status_code == 403


# --- what members see ---


async def test_the_export_lists_the_folders_the_roles_reach(client, db_session):
    _, tokens = await _admin(client, db_session, "sf_export")
    await _folder(db_session, "Tous", member="read", staff="write")
    await _folder(db_session, "Bureau", admin="manage")
    await _folder(db_session, "Staff", staff="write")

    export = (await client.get("/user/me/export", headers=_auth(tokens))).json()

    assert export["shared_folders"] == [
        {"name": "Bureau", "permission": "manage"},
        {"name": "Tous", "permission": "read"},
    ]


async def test_the_listing_marks_shared_folders_and_their_permission(client):
    def node(name, permissions, mounted=False, shared=False):
        return SimpleNamespace(
            name=name,
            user_path=name,
            is_dir=True,
            is_mounted=mounted,
            is_shared=shared,
            etag="e",
            file_id="1oc",
            info=SimpleNamespace(
                size=0,
                mimetype="httpd/unix-directory",
                last_modified=None,
                permissions=permissions,
            ),
        )

    nc = MagicMock()
    nc.files.listdir.return_value = [
        node("Notes", "RGDNVCK"),
        node("Tous", "MG", mounted=True),
        node("Staff", "MGCK", mounted=True),
    ]
    _, tokens = await _register_and_login(client, "sf_listing")

    with patch.object(storage, "_nc", return_value=nc):
        resp = await client.get("/storage/", headers=_auth(tokens))

    marks = {n["name"]: (n["shared"], n["can_write"]) for n in resp.json()}
    assert marks == {
        "Notes": (False, True),
        "Tous": (True, False),
        "Staff": (True, True),
    }


def test_over_quota_is_reported_as_such():
    # What a member with no personal space gets on upload: #255 tells them so.
    from app.core.nextcloud import nc_exception_to_http

    assert nc_exception_to_http(NextcloudException(507, "")).status_code == 507


# --- two backend replicas (k8s runs two) ---


async def _other_replica_sets(folder_id: int, nc_folder_id: int | None) -> None:
    """What the other replica commits meanwhile, through its own session."""
    from tests import conftest

    async with conftest._session_factory() as other:
        row = await other.get(SharedFolder, folder_id)
        row.nc_folder_id = nc_folder_id
        await other.commit()


async def test_a_folder_the_other_replica_just_created_isnt_created_again(
    db_session, nc
):
    folder = await _folder(db_session, "Tous", member="read")  # loaded: no id yet
    theirs = (await nc.ocs("POST", sf.FOLDERS_API, json={"mountpoint": "Tous"}))["id"]
    await _other_replica_sets(folder.id, theirs)

    await sf.push_folder(db_session, folder)

    assert folder.nc_folder_id == theirs
    assert list(nc.fake.folders) == [theirs]
    assert nc.fake.folders[theirs]["groups"] == {"assocore-member": 1}


async def test_a_replacement_the_other_replica_made_is_kept(db_session, nc):
    folder = await _folder(db_session, "Staff", staff="write")
    await sf.push_folder(db_session, folder)
    del nc.fake.folders[folder.nc_folder_id]  # deleted in Nextcloud by hand
    # The other replica noticed first and created the replacement:
    theirs = (await nc.ocs("POST", sf.FOLDERS_API, json={"mountpoint": "Staff"}))["id"]
    await _other_replica_sets(folder.id, theirs)

    await sf.push_folder(db_session, folder)

    assert folder.nc_folder_id == theirs
    assert list(nc.fake.folders) == [theirs]


async def test_a_team_folder_left_without_its_id_is_taken_over(db_session, nc):
    # The database lost the ID (restored, reset, or a crash before the commit)
    # while Nextcloud kept the folder: creating it again would answer 400 (#415).
    folder = await _folder(db_session, "Tous", member="read")
    await sf.push_folder(db_session, folder)
    kept = folder.nc_folder_id
    nc.fake.folders[kept]["groups"] = {"intruders": 31}
    folder.nc_folder_id = None
    await db_session.commit()

    await sf.push_folder(db_session, folder)

    assert folder.nc_folder_id == kept
    assert list(nc.fake.folders) == [kept]
    assert nc.fake.folders[kept]["groups"] == {"assocore-member": 1}


async def test_a_namesake_another_row_points_to_is_not_taken(db_session, nc):
    # Renamed in Nextcloud by hand to another folder's name: not ours to take.
    staff = await _folder(db_session, "Staff", staff="write")
    await sf.push_folder(db_session, staff)
    nc.fake.folders[staff.nc_folder_id]["mount_point"] = "Tous"
    tous = await _folder(db_session, "Tous", member="read")

    with pytest.raises(NextcloudException):
        await sf.push_folder(db_session, tous)
    assert tous.nc_folder_id is None


async def test_seeding_tolerates_the_other_replica_seeding_first(db_session):
    from sqlalchemy.exc import IntegrityError

    real_commit = db_session.commit
    calls = []

    async def commit():
        calls.append(1)
        if len(calls) == 1:
            # The other replica's rows landed between the check and the insert.
            raise IntegrityError("INSERT", {}, Exception("Duplicate entry 'Tous'"))
        await real_commit()

    with patch.object(db_session, "commit", side_effect=commit):
        await sf.seed_shared_folders(db_session)  # no crash at startup

    assert (await db_session.execute(select(SharedFolder))).first() is None
