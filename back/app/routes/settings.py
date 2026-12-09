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

IMAGE_FOLDER = f"{app_files.ROOT}/Branding"
IMAGE_MAX_BYTES = 1024 * 1024
IMAGE_RAW_MAX_BYTES = 10 * 1024 * 1024
IMAGE_TYPES = {"jpg": "image/jpeg", "png": "image/png"}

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
# Images printed on documents (F10): the logo, and the tax receipts' signature
# ---------------------------------------------------------------------------


def _storage_unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
    )


async def _replace_image(
    session: AsyncSession, key: str, path: str | None, admin: User
) -> SettingsOut:
    old = getattr(await load_settings(session), key)
    values = await save_settings(session, {key: path}, admin.id)
    if old and old != path:
        try:
            await app_files.remove(old)
        except Exception:
            log.warning("Could not remove the previous %s", key, exc_info=True)
    return SettingsOut(values=values, info=settings_info())


async def _store_image(
    session: AsyncSession, file: UploadFile, key: str, stem: str, admin: User
) -> SettingsOut:
    raw = await file.read(IMAGE_RAW_MAX_BYTES + 1)
    if len(raw) > IMAGE_RAW_MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="Image too large")
    try:
        # JPEG or PNG: what every PDF renderer reads. No metadata survives.
        image = await asyncio.to_thread(reencode, raw, IMAGE_MAX_BYTES, mail_safe=True)
    except InvalidImage as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
    # A new name each time: documents rendered meanwhile read either one whole.
    path = posixpath.join(IMAGE_FOLDER, f"{stem}-{uuid.uuid4().hex}.{image.extension}")
    try:
        await app_files.put(path, image.data)
    except Exception:
        log.warning("Could not store the %s", key, exc_info=True)
        raise _storage_unavailable()
    return await _replace_image(session, key, path, admin)


async def _serve_image(session: AsyncSession, key: str) -> Response:
    path = getattr(await load_settings(session), key)
    if not path:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No image")
    try:
        data = await app_files.get(path)
    except Exception:
        log.warning("Could not read the %s", key, exc_info=True)
        raise _storage_unavailable()
    return Response(
        content=data,
        media_type=IMAGE_TYPES.get(posixpath.splitext(path)[1][1:], "image/png"),
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )


_IMAGE_RESPONSES = {200: {"content": {"image/png": {}, "image/jpeg": {}}}}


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
    return await _store_image(session, file, "association_logo_path", "logo", admin)


@router.delete(
    "/logo",
    response_model=SettingsOut,
    summary="Remove the association's logo (admins only)",
)
async def delete_logo(
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> SettingsOut:
    return await _replace_image(session, "association_logo_path", None, admin)


@router.get("/logo", summary="The association's logo", responses=_IMAGE_RESPONSES)
async def get_logo(session: AsyncSession = Depends(get_session)) -> Response:
    return await _serve_image(session, "association_logo_path")


@router.post(
    "/signature",
    response_model=SettingsOut,
    summary="Upload the signature printed on tax receipts (admins only)",
)
async def upload_signature(
    file: UploadFile = File(...),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> SettingsOut:
    return await _store_image(
        session, file, "tax_receipt_signature_path", "signature", admin
    )


@router.delete(
    "/signature",
    response_model=SettingsOut,
    summary="Remove the tax receipts' signature (admins only)",
)
async def delete_signature(
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> SettingsOut:
    return await _replace_image(session, "tax_receipt_signature_path", None, admin)


@router.get(
    "/signature",
    summary="The tax receipts' signature (admins only: it is a person's)",
    responses=_IMAGE_RESPONSES,
    dependencies=[Depends(require_admin)],
)
async def get_signature(session: AsyncSession = Depends(get_session)) -> Response:
    return await _serve_image(session, "tax_receipt_signature_path")
