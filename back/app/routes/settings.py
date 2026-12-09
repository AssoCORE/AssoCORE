"""Association-wide settings: read by any logged-in user, changed by admins."""

import asyncio
import logging
import posixpath
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core.dependencies import get_current_user, require_admin
from app.core.finance import FiscalYearLocked, check_start_month_change
from app.core.images import InvalidImage, reencode
from app.core.shared_folders import enqueue_sync_all
from app.core.settings import (
    AppSettings,
    SettingsUpdate,
    load_settings,
    save_settings,
    settings_info,
)
from app.db import get_session
from app.db.models import User
from app.schemas.settings import SettingsOut

log = logging.getLogger(__name__)

LOGO_FOLDER = f"{app_files.ROOT}/Branding"
LOGO_MAX_BYTES = 1024 * 1024
LOGO_RAW_MAX_BYTES = 10 * 1024 * 1024
LOGO_TYPES = {"jpg": "image/jpeg", "png": "image/png"}

router = APIRouter(
    prefix="/settings", tags=["settings"], dependencies=[Depends(get_current_user)]
)


@router.get(
    "/",
    response_model=SettingsOut,
    summary="The current settings, with their defaults and bounds",
)
async def get_settings(session: AsyncSession = Depends(get_session)) -> SettingsOut:
    return SettingsOut(values=await load_settings(session), info=settings_info())


@router.put(
    "/",
    response_model=SettingsOut,
    summary="Change settings (admins only). Keys left out are unchanged, null resets one to its default",
)
async def put_settings(
    body: SettingsUpdate,  # type: ignore[valid-type]
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> SettingsOut:
    changes = body.model_dump(exclude_unset=True)
    if "fiscal_year_start_month" in changes:
        # null resets it to its default, which is a change like any other.
        new_month = changes["fiscal_year_start_month"]
        if new_month is None:
            new_month = AppSettings.model_fields["fiscal_year_start_month"].default
        try:
            await check_start_month_change(session, new_month)
        except FiscalYearLocked as e:
            raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    values = await save_settings(session, changes, admin.id)
    if any(key.startswith("nc_quota_") for key in changes):
        # Everyone's personal space follows (#250), through the nextcloud_jobs queue.
        await enqueue_sync_all(session)
        await session.commit()
    return SettingsOut(values=values, info=settings_info())


# ---------------------------------------------------------------------------
# The logo printed on documents (F10)
# ---------------------------------------------------------------------------


def _storage_unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
    )


async def _replace_logo(
    session: AsyncSession, path: str | None, admin: User
) -> SettingsOut:
    old = (await load_settings(session)).association_logo_path
    values = await save_settings(session, {"association_logo_path": path}, admin.id)
    if old and old != path:
        try:
            await app_files.remove(old)
        except Exception:
            log.warning("Could not remove the previous logo", exc_info=True)
    return SettingsOut(values=values, info=settings_info())


@router.post(
    "/logo",
    response_model=SettingsOut,
    summary="Upload the association's logo, printed on its documents (admins only)",
)
async def upload_logo(
    file: UploadFile = File(...),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> SettingsOut:
    raw = await file.read(LOGO_RAW_MAX_BYTES + 1)
    if len(raw) > LOGO_RAW_MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="Image too large")
    try:
        # JPEG or PNG: what every PDF renderer reads. No metadata survives.
        image = await asyncio.to_thread(reencode, raw, LOGO_MAX_BYTES, mail_safe=True)
    except InvalidImage as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    # A new name each time: documents rendered meanwhile read either one whole.
    path = posixpath.join(LOGO_FOLDER, f"logo-{uuid.uuid4().hex}.{image.extension}")
    try:
        await app_files.put(path, image.data)
    except Exception:
        log.warning("Could not store the logo", exc_info=True)
        raise _storage_unavailable()
    return await _replace_logo(session, path, admin)


@router.delete(
    "/logo",
    response_model=SettingsOut,
    summary="Remove the association's logo (admins only)",
)
async def delete_logo(
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> SettingsOut:
    return await _replace_logo(session, None, admin)


@router.get(
    "/logo",
    summary="The association's logo",
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}}}},
)
async def get_logo(session: AsyncSession = Depends(get_session)) -> Response:
    path = (await load_settings(session)).association_logo_path
    if not path:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No logo")
    try:
        data = await app_files.get(path)
    except Exception:
        log.warning("Could not read the logo", exc_info=True)
        raise _storage_unavailable()
    return Response(
        content=data,
        media_type=LOGO_TYPES.get(posixpath.splitext(path)[1][1:], "image/png"),
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )
