"""Shared folders administration (#250): which roles reach which Team folder.

The tables are the source of truth. A change is pushed to Nextcloud at once, best
effort, and `sync_shared_folders` (core/shared_folders.py) repairs whatever that
missed within 10 minutes. Deleting is the exception: it deletes the folder's files,
so it happens in Nextcloud first, and not at all while Nextcloud can't be reached.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_admin
from app.core.pagination import limit_param, offset_param, paginate
from app.core.shared_folders import delete_nc_folder, push_folder, role_names_by_id
from app.db import get_session
from app.db.models import Role, SharedFolder, SharedFolderRole, User
from app.schemas.classes import (
    Page,
    SharedFolderGrant,
    SharedFolderIn,
    SharedFolderOut,
)

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/storage/shared-folders",
    tags=["storage"],
    dependencies=[Depends(require_admin)],
)


def _out(folder: SharedFolder, names: dict[int, str]) -> SharedFolderOut:
    return SharedFolderOut(
        id=folder.id,
        name=folder.name,
        quota_bytes=folder.quota_bytes,
        roles=[
            SharedFolderGrant(role=names[g.role_id], permission=g.permission)
            for g in sorted(folder.roles, key=lambda g: names[g.role_id])
        ],
        in_nextcloud=folder.nc_folder_id is not None,
        created_at=folder.created_at,
    )


async def _role_ids(session: AsyncSession, body: SharedFolderIn) -> dict[int, str]:
    """Role id → permission. Unknown roles answer 422."""
    names = {g.role for g in body.roles}
    roles = {
        r.name: r.id
        for r in (await session.execute(select(Role).where(Role.name.in_(names))))
        .scalars()
        .all()
    }
    unknown = names - set(roles)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown role(s): {', '.join(sorted(unknown))}",
        )
    return {roles[g.role]: g.permission for g in body.roles}


async def _get(session: AsyncSession, folder_id: int) -> SharedFolder:
    folder = await session.get(SharedFolder, folder_id)
    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such folder"
        )
    return folder


async def _commit(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A shared folder already has this name",
        ) from None


async def _push_now(session: AsyncSession, folder_id: int) -> SharedFolderOut:
    """Push the committed folder to Nextcloud, best effort, and return it."""
    folder = await _get(session, folder_id)
    try:
        await push_folder(session, folder)
        await session.commit()
    except Exception as e:
        await session.rollback()
        log.warning(
            "Shared folder %d not pushed to Nextcloud yet (%s): the sync retries",
            folder_id,
            type(e).__name__,
        )
    folder = await _get(session, folder_id)
    await session.refresh(folder)
    return _out(folder, await role_names_by_id(session))


@router.get(
    "/", response_model=Page[SharedFolderOut], summary="List the shared folders"
)
async def list_shared_folders(
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(SharedFolder).order_by(SharedFolder.name, SharedFolder.id)
    names = await role_names_by_id(session)
    return await paginate(
        session, stmt, limit, offset, transform=lambda f: _out(f, names)
    )


@router.post(
    "/",
    response_model=SharedFolderOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a shared folder and grant it to roles",
)
async def create_shared_folder(
    body: SharedFolderIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    grants = await _role_ids(session, body)
    folder = SharedFolder(
        name=body.name,
        quota_bytes=body.quota_bytes,
        roles=[SharedFolderRole(role_id=r, permission=p) for r, p in grants.items()],
    )
    session.add(folder)
    await _commit(session)
    log.info("Admin %d created shared folder %d", admin.id, folder.id)
    return await _push_now(session, folder.id)


@router.put(
    "/{folder_id}",
    response_model=SharedFolderOut,
    summary="Rename a shared folder, change its quota or which roles reach it",
)
async def update_shared_folder(
    folder_id: int,
    body: SharedFolderIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    folder = await _get(session, folder_id)
    grants = await _role_ids(session, body)
    folder.name = body.name
    folder.quota_bytes = body.quota_bytes
    # In place: replacing the rows would insert a (folder, role) key before
    # deleting the old one.
    for grant in list(folder.roles):
        if grant.role_id in grants:
            grant.permission = grants.pop(grant.role_id)
        else:
            folder.roles.remove(grant)
    folder.roles.extend(
        SharedFolderRole(role_id=r, permission=p) for r, p in grants.items()
    )
    await _commit(session)
    log.info("Admin %d changed shared folder %d", admin.id, folder_id)
    return await _push_now(session, folder_id)


@router.delete(
    "/{folder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a shared folder and every file in it",
    responses={503: {"description": "Nextcloud unreachable: nothing was deleted"}},
)
async def delete_shared_folder(
    folder_id: int,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    folder = await _get(session, folder_id)
    if folder.nc_folder_id is not None:
        try:
            await delete_nc_folder(folder.nc_folder_id)
        except Exception as e:
            log.warning(
                "Shared folder %d not deleted: Nextcloud failed (%s)",
                folder_id,
                type(e).__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Nextcloud unreachable: the folder wasn't deleted",
            ) from None
    await session.delete(folder)
    await session.commit()
    log.info("Admin %d deleted shared folder %d", admin.id, folder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
