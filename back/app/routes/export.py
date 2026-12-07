"""The authenticated user's data export (GDPR art. 15 and 20)."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.dependencies import get_current_user, require_admin
from app.core.export import build_export
from app.db import get_session
from app.db.models import User

router = APIRouter(tags=["user"])


@router.get(
    "/user/me/export",
    summary="Download everything AssoCORE stores about you, as JSON",
)
async def export_me(
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    response.headers["Content-Disposition"] = (
        'attachment; filename="assocore-export.json"'
    )
    response.headers["Cache-Control"] = "no-store"
    return await build_export(session, current_user)


@router.get(
    "/user/{user_id}/export",
    summary="Download everything AssoCORE stores about a member (admin)",
    dependencies=[Depends(require_admin)],
)
async def export_user(
    user_id: int,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """For access requests the association answers on a member's behalf (by
    post, or for someone who can no longer log in)."""
    user = (
        await session.execute(
            select(User).options(selectinload(User.roles)).where(User.id == user_id)
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="assocore-export-user-{user_id}.json"'
    )
    response.headers["Cache-Control"] = "no-store"
    return await build_export(session, user)
