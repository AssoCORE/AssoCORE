"""Association-wide settings: read by any logged-in user, changed by admins."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_admin
from app.core.finance import FiscalYearLocked, check_start_month_change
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
