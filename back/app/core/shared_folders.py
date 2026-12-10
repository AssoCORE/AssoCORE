"""Shared folders and personal space, by role (#250).

Roles reach Nextcloud as groups `assocore-<role>`. Two things follow them:

- **Shared folders** are Nextcloud Team folders granted to those groups. The
  `shared_folders` and `shared_folder_roles` tables are the source of truth, and
  `sync_shared_folders` pushes them to the Team folders app every 10 minutes
  (sooner after a failure, see `core/worker.py`): it creates the folders
  Nextcloud doesn't have yet and repairs any drift.
- **Personal space**: a member's Nextcloud quota is the largest `nc_quota_<role>_mb`
  setting among their roles.

A member's groups and quota are applied by a `sync` job in the `nextcloud_jobs`
queue, retried until Nextcloud takes it. It is queued on every role change, after
registration, when a quota setting changes (for everyone) and by the daily
reconcile, which also covers members registered before this existed.
"""

import logging
from datetime import timedelta
from urllib.parse import quote

from nc_py_api import AsyncNextcloud
from nc_py_api._exceptions import NextcloudException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.export import export_section
from app.core.nextcloud import get_async_admin_nc, owns_account
from app.core.roles import (
    ROLE_ADMIN,
    ROLE_MEMBER,
    ROLE_STAFF,
    RoleChange,
    on_roles_changed,
)
from app.core.settings import AppSettings, load_settings
from app.core.worker import poller

log = logging.getLogger(__name__)

GROUP_PREFIX = "assocore-"
FOLDERS_API = "/index.php/apps/groupfolders/folders"
# Nextcloud's permission bits: read 1, update 2, create 4, delete 8, share 16.
# Never share: a member could otherwise publish the association's files by link.
# `manage` also lets the role set per-file permissions inside the folder (ACL).
NC_PERMISSIONS = {"read": 1, "write": 15, "manage": 15}
PERMISSION_RANK = {"read": 0, "write": 1, "manage": 2}
NO_QUOTA = -3  # the Team folders app's "unlimited"
MB = 1024 * 1024

# Created once, when the table is empty at startup. Admins edit them afterwards.
DEFAULT_FOLDERS = (
    ("Tous", {ROLE_MEMBER: "read", ROLE_STAFF: "write"}),
    ("Staff", {ROLE_STAFF: "write"}),
    ("Bureau", {ROLE_ADMIN: "write"}),
)


def role_group(role_name: str) -> str:
    return GROUP_PREFIX + role_name


def quota_bytes(settings: AppSettings, role_names) -> int:
    """The personal space of someone holding `role_names`: the largest of theirs.
    A role without a setting of its own gives none."""
    return (
        max(
            (getattr(settings, f"nc_quota_{r}_mb", 0) for r in role_names),
            default=0,
        )
        * MB
    )


async def _ensure_group(nc: AsyncNextcloud, group: str) -> None:
    try:
        await nc.users_groups.create(group)
    except NextcloudException as e:
        if e.status_code != 102:  # OCS: the group already exists
            raise


async def role_names_by_id(session: AsyncSession) -> dict[int, str]:
    """Every role's name, by id. Read rather than through `SharedFolderRole.role`:
    a grant created in the same session hasn't loaded it, and an async session
    can't load it lazily."""
    from app.db.models import Role

    return dict((await session.execute(select(Role.id, Role.name))).all())


async def _role_names(session: AsyncSession, user_id: int) -> list[str]:
    from app.db.models import Role, user_roles

    return list(
        (
            await session.execute(
                select(Role.name)
                .join(user_roles, user_roles.c.role_id == Role.id)
                .where(user_roles.c.user_id == user_id)
            )
        ).scalars()
    )


# ---------------------------------------------------------------------------
# A member's groups and quota
# ---------------------------------------------------------------------------


async def sync_member(session: AsyncSession, user_id: int, login: str) -> None:
    """Make the member's `assocore-*` groups and quota match their roles.
    Raises to have the job retried."""
    nc = get_async_admin_nc()
    if not await owns_account(nc, login):
        return  # gone, or not AssoCORE's to change (#374)
    info = await nc.users.get_user(login)
    roles = await _role_names(session, user_id)

    wanted = {role_group(r) for r in roles}
    current = {g for g in info.groups if g.startswith(GROUP_PREFIX)}
    for group in sorted(wanted - current):
        await _ensure_group(nc, group)
        await nc.users.add_to_group(login, group)
    for group in sorted(current - wanted):
        await nc.users.remove_from_group(login, group)

    quota = quota_bytes(await load_settings(session), roles)
    if (info.quota or {}).get("quota") != quota:
        await nc.users.edit(login, quota=str(quota))
    if wanted != current or (info.quota or {}).get("quota") != quota:
        log.info("Synced the Nextcloud groups and quota of user %d", user_id)


def enqueue_sync(session: AsyncSession, user_id: int, login: str) -> None:
    """Queue a sync of the member (the caller commits). A duplicate costs one
    read: a sync changes only what differs."""
    from app.core.nextcloud_jobs import SYNC, enqueue

    enqueue(session, SYNC, login, user_id)


async def enqueue_sync_all(session: AsyncSession) -> int:
    """Queue a sync of every member without one pending (the caller commits)."""
    from app.core.nextcloud_jobs import SYNC
    from app.core.worker import PENDING
    from app.db.models import NextcloudAccount, NextcloudJob

    pending = select(NextcloudJob.user_id).where(
        NextcloudJob.action == SYNC,
        NextcloudJob.status == PENDING,
        NextcloudJob.user_id.is_not(None),
    )
    accounts = (
        await session.execute(
            select(NextcloudAccount.user_id, NextcloudAccount.nc_username).where(
                ~NextcloudAccount.user_id.in_(pending)
            )
        )
    ).all()
    for user_id, login in accounts:
        enqueue_sync(session, user_id, login)
    return len(accounts)


@on_roles_changed
async def _sync_after_role_change(session: AsyncSession, change: RoleChange) -> None:
    from app.db.models import NextcloudAccount

    login = (
        await session.execute(
            select(NextcloudAccount.nc_username).where(
                NextcloudAccount.user_id == change.user_id
            )
        )
    ).scalar_one_or_none()
    if login is None:
        return  # the reconcile adds the account row, then a sync
    enqueue_sync(session, change.user_id, login)
    await session.commit()


# ---------------------------------------------------------------------------
# Shared folders: pushing the tables to the Team folders app
# ---------------------------------------------------------------------------


async def _folder_state(nc: AsyncNextcloud, nc_folder_id: int) -> dict | None:
    try:
        return await nc.ocs("GET", f"{FOLDERS_API}/{nc_folder_id}")
    except NextcloudException as e:
        if e.status_code == 404:
            return None
        raise


async def _create(session: AsyncSession, folder, nc: AsyncNextcloud) -> dict | None:
    """Create the folder in Nextcloud, once: the row stays locked meanwhile, so two
    backend replicas can't both create it. None when another one holds it.

    `nc_folder_id` is read again under the lock: `folder` was loaded before it, so
    the other replica may have created the folder since.
    """
    from app.db.models import SharedFolder

    row = (
        await session.execute(
            select(SharedFolder.id, SharedFolder.nc_folder_id)
            .where(SharedFolder.id == folder.id)
            .with_for_update(skip_locked=True)
        )
    ).one_or_none()
    if row is None:
        return None  # locked by the other replica, or deleted
    if row.nc_folder_id is not None:
        set_committed_value(folder, "nc_folder_id", row.nc_folder_id)
        await session.commit()  # releases the lock
        return await _folder_state(nc, row.nc_folder_id)
    state = await _unclaimed_namesake(session, folder, nc)
    if state is not None:
        folder.nc_folder_id = state["id"]
        await session.commit()
        log.info("Shared folder %d took over its Team folder in Nextcloud", folder.id)
        return state
    state = await nc.ocs("POST", FOLDERS_API, json={"mountpoint": folder.name})
    folder.nc_folder_id = state["id"]
    await session.commit()
    log.info("Created shared folder %d in Nextcloud", folder.id)
    return state


async def _unclaimed_namesake(
    session: AsyncSession, folder, nc: AsyncNextcloud
) -> dict | None:
    """The Team folder already named like `folder` that no row points to, if any.

    Nextcloud refuses a second folder with the same mount point (400), so one left
    without its row's ID would block the creation for good: after the database was
    restored or reset while Nextcloud's data was kept, or a crash between the
    creation and the commit of its ID (#415). The push that follows repairs its
    groups, quota and ACL like any drift.
    """
    from app.db.models import SharedFolder

    listed = await nc.ocs("GET", FOLDERS_API)
    # PHP encodes an empty array as a JSON list, a filled one as an object.
    for state in listed.values() if isinstance(listed, dict) else listed:
        if state["mount_point"] != folder.name:
            continue
        claimed = await session.scalar(
            select(SharedFolder.id).where(SharedFolder.nc_folder_id == state["id"])
        )
        return None if claimed is not None else state
    return None


async def push_folder(session: AsyncSession, folder) -> int:
    """Make the Team folder match `folder`. Returns how many changes that took.

    Every call is idempotent: it reads the folder's state and changes only what
    differs. A folder deleted in Nextcloud by hand is created again, empty.
    """
    from app.db.models import SharedFolder

    nc = get_async_admin_nc()
    changes = 0
    state = None
    if folder.nc_folder_id is not None:
        state = await _folder_state(nc, folder.nc_folder_id)
        if state is None:
            log.warning(
                "Shared folder %d was gone from Nextcloud: creating it again", folder.id
            )
            # Only if it still names the folder that's gone: the other replica may
            # have created the new one already.
            await session.execute(
                update(SharedFolder)
                .where(
                    SharedFolder.id == folder.id,
                    SharedFolder.nc_folder_id == folder.nc_folder_id,
                )
                .values(nc_folder_id=None)
            )
            set_committed_value(folder, "nc_folder_id", None)
            await session.commit()
    if state is None:
        state = await _create(session, folder, nc)
        if state is None:
            return 0
        changes += 1
    url = f"{FOLDERS_API}/{folder.nc_folder_id}"
    names = await role_names_by_id(session)

    if state["mount_point"] != folder.name:
        await nc.ocs("PUT", url, json={"mountPoint": folder.name})
        changes += 1
    quota = folder.quota_bytes if folder.quota_bytes is not None else NO_QUOTA
    if state["quota"] != quota:
        await nc.ocs("POST", f"{url}/quota", json={"quota": quota})
        changes += 1

    wanted = {
        role_group(names[fr.role_id]): NC_PERMISSIONS[fr.permission]
        for fr in folder.roles
    }
    # The app answers [] rather than {} for a folder without groups.
    current = state["groups"] if isinstance(state["groups"], dict) else {}
    for group, bits in sorted(wanted.items()):
        if group not in current:
            await _ensure_group(nc, group)
            await nc.ocs("POST", f"{url}/groups", json={"group": group})
            changes += 1
        if current.get(group) != bits:
            await nc.ocs(
                "POST",
                f"{url}/groups/{quote(group, safe='')}",
                json={"permissions": bits},
            )
            changes += 1
    for group in sorted(set(current) - set(wanted)):
        await nc.ocs("DELETE", f"{url}/groups/{quote(group, safe='')}")
        changes += 1

    managers = {
        role_group(names[fr.role_id])
        for fr in folder.roles
        if fr.permission == "manage"
    }
    if bool(state["acl"]) != bool(managers):
        await nc.ocs("POST", f"{url}/acl", json={"acl": bool(managers)})
        changes += 1
    current_managers = {
        m["id"] for m in state.get("manage") or [] if m.get("type") == "group"
    }
    for group, manage in [(g, True) for g in sorted(managers - current_managers)] + [
        (g, False) for g in sorted(current_managers - managers)
    ]:
        await nc.ocs(
            "POST",
            f"{url}/manageACL",
            json={"mappingType": "group", "mappingId": group, "manageAcl": manage},
        )
        changes += 1
    return changes


async def delete_nc_folder(nc_folder_id: int) -> None:
    """Delete the Team folder and its files. Already gone is fine."""
    try:
        await get_async_admin_nc().ocs("DELETE", f"{FOLDERS_API}/{nc_folder_id}")
    except NextcloudException as e:
        if e.status_code != 404:
            raise


@poller("sync_shared_folders", every=timedelta(minutes=10))
async def sync_shared_folders(session: AsyncSession) -> int:
    from app.db.models import SharedFolder

    folder_ids = list((await session.execute(select(SharedFolder.id))).scalars())
    changes = 0
    error: Exception | None = None
    for folder_id in folder_ids:
        folder = await session.get(SharedFolder, folder_id)
        if folder is None:
            continue
        try:
            changes += await push_folder(session, folder)
        except Exception as e:
            # One folder Nextcloud refuses must not hold up the others.
            log.warning(
                "Shared folder %d not synced to Nextcloud: %s",
                folder_id,
                type(e).__name__,
            )
            await session.rollback()
            error = e
    await session.commit()
    if changes:
        log.info("Shared folders: %d change(s) pushed to Nextcloud", changes)
    if error is not None:
        # The worker retries a raising poller within seconds instead of in 10
        # minutes: at every stack start, Nextcloud is still booting (#413).
        raise error
    return changes


async def seed_shared_folders(session: AsyncSession) -> None:
    """The default folders, when there are none (a new installation). Nextcloud
    gets them at the poller's next run."""
    from app.db.models import Role, SharedFolder, SharedFolderRole

    if (await session.execute(select(SharedFolder.id).limit(1))).first():
        return
    roles = {r.name: r for r in (await session.execute(select(Role))).scalars().all()}
    for name, grants in DEFAULT_FOLDERS:
        session.add(
            SharedFolder(
                name=name,
                roles=[
                    SharedFolderRole(role_id=roles[r].id, permission=p)
                    for r, p in grants.items()
                    if r in roles
                ],
            )
        )
    try:
        await session.commit()
    except IntegrityError:
        # The other backend replica seeded them first (k8s runs two): theirs do.
        await session.rollback()
        return
    log.info("Seeded the default shared folders")


# ---------------------------------------------------------------------------
# GDPR
# ---------------------------------------------------------------------------


@export_section("shared_folders")
async def _export_shared_folders(session: AsyncSession, user) -> list[dict]:
    """The shared folders the user's roles reach, with their strongest permission.
    The files are the association's: Nextcloud serves them."""
    from app.db.models import SharedFolder, SharedFolderRole, user_roles

    rows = (
        await session.execute(
            select(SharedFolder.name, SharedFolderRole.permission)
            .join(SharedFolderRole, SharedFolderRole.folder_id == SharedFolder.id)
            .join(user_roles, user_roles.c.role_id == SharedFolderRole.role_id)
            .where(user_roles.c.user_id == user.id)
        )
    ).all()
    best: dict[str, str] = {}
    for name, permission in rows:
        if PERMISSION_RANK[permission] > PERMISSION_RANK.get(best.get(name), -1):
            best[name] = permission
    return [{"name": n, "permission": p} for n, p in sorted(best.items())]
