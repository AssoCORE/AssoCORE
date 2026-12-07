"""Association-wide settings: read by any logged-in user, changed by admins."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_admin
from app.core.settings import (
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


@router.get("/", response_model=SettingsOut, summary="The current settings, with their defaults and bounds")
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
    values = await save_settings(session, body.model_dump(exclude_unset=True), admin.id)
    return SettingsOut(values=values, info=settings_info())
