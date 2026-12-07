"""The member directory (E1): how members find each other.

Open to every logged-in member, since accounts are invitation-only (A2).
`GET /user/` stays admin-only: the directory shows a `MemberCard` (names and
username), never an email or phone.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.pagination import limit_param, offset_param, paginate
from app.db import get_session
from app.db.models import User
from app.schemas.classes import Page
from app.schemas.members import MemberCard

router = APIRouter(
    prefix="/directory", tags=["directory"], dependencies=[Depends(get_current_user)]
)


@router.get("/", response_model=Page[MemberCard], summary="Find a member by name or username")
async def directory(
    q: str | None = Query(default=None, max_length=128, description="Part of a name or username"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(User).order_by(User.name, User.firstname, User.id)
    if q:
        term = f"%{q}%"
        stmt = stmt.where(
            or_(User.firstname.ilike(term), User.name.ilike(term), User.username.ilike(term))
        )
    return await paginate(session, stmt, limit, offset)
