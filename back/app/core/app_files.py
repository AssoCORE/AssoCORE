"""Files the application owns, kept in the admin Nextcloud under `AssoCORE/`.

Feed images (F9) and chat attachments (F6) now, newsletter images (F5), receipts (F12) and inventory
photos (F13) later. They are never in a member's own Nextcloud: the API serves
them after its own access check. Tests replace this module's functions.

Deleting is best-effort here; each feature also reconciles its folder against
its table (`orphans()`), so a file whose delete failed is still removed later.
"""

import posixpath
from datetime import datetime, timedelta, timezone

from nc_py_api._exceptions import NextcloudException

from app.core.nextcloud import get_async_admin_nc

ROOT = "AssoCORE"


async def put(path: str, data: bytes) -> None:
    nc = get_async_admin_nc()
    await nc.files.makedirs(posixpath.dirname(path), exist_ok=True)
    await nc.files.upload(path, data)


async def get(path: str) -> bytes:
    return await get_async_admin_nc().files.download(path)


async def remove(path: str) -> None:
    await get_async_admin_nc().files.delete(path, not_fail=True)


async def folders(folder: str) -> list[str]:
    """The subfolders of `folder` (paths), or none when it doesn't exist."""
    try:
        nodes = await get_async_admin_nc().files.listdir(folder)
    except NextcloudException as e:
        if e.status_code == 404:
            return []
        raise
    return [n.user_path.rstrip("/") for n in nodes if n.is_dir]


async def orphans(folder: str, known: set[str], older_than: timedelta) -> list[str]:
    """Files in `folder` that no row references (`known` paths) and that are
    older than `older_than`, so an upload whose row isn't committed yet is spared."""
    try:
        nodes = await get_async_admin_nc().files.listdir(folder)
    except NextcloudException as e:
        if e.status_code == 404:
            return []
        raise
    cutoff = datetime.now(timezone.utc) - older_than
    found = []
    for node in nodes:
        if node.is_dir:
            continue
        path = node.user_path.rstrip("/")
        modified = node.info.last_modified
        if isinstance(modified, datetime) and modified.tzinfo is None:
            modified = modified.replace(tzinfo=timezone.utc)
        if path not in known and isinstance(modified, datetime) and modified < cutoff:
            found.append(path)
    return found
