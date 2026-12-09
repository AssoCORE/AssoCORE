"""Billing contacts (F10, #316): who third-party invoices go to. Treasurers and
admins only. Invoices copy a contact's details when drafted: editing or deleting
it never changes an issued invoice."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import invoices
from app.core.dependencies import get_current_user, require_roles
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import FINANCE_ROLES
from app.db.database import get_session
from app.db.models import BillingContact, User
from app.schemas.classes import Page
from app.schemas.invoices import ContactIn, ContactOut

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/billing-contact",
    tags=["billing-contact"],
    dependencies=[Depends(get_current_user), Depends(require_roles(*FINANCE_ROLES))],
)


async def _get(session: AsyncSession, contact_id: int) -> BillingContact:
    contact = await session.get(BillingContact, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Contact not found")
    return contact


@router.get("/", response_model=Page[ContactOut], summary="Billing contacts")
async def list_contacts(
    q: str | None = Query(None, max_length=100, description="Part of the name or email"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(BillingContact).order_by(BillingContact.name, BillingContact.id)
    if q:
        stmt = stmt.where(
            or_(
                BillingContact.name.icontains(q, autoescape=True),
                BillingContact.email.icontains(q, autoescape=True),
            )
        )
    return await paginate(session, stmt, limit, offset, ContactOut.model_validate)


@router.post(
    "/",
    response_model=ContactOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a billing contact",
)
async def create_contact(
    body: ContactIn,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    contact = BillingContact(**body.model_dump(mode="json"))
    session.add(contact)
    await session.commit()
    log.info("User %d added billing contact %d", current_user.id, contact.id)
    return contact


@router.get("/{contact_id}", response_model=ContactOut, summary="A billing contact")
async def get_contact(contact_id: int, session: AsyncSession = Depends(get_session)):
    return await _get(session, contact_id)


@router.put(
    "/{contact_id}",
    response_model=ContactOut,
    summary="Change a billing contact. Issued invoices keep the details they had",
)
async def update_contact(
    contact_id: int,
    body: ContactIn,
    session: AsyncSession = Depends(get_session),
):
    contact = await _get(session, contact_id)
    for field, value in body.model_dump(mode="json").items():
        setattr(contact, field, value)
    await session.commit()
    return contact


@router.delete(
    "/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a billing contact. Its invoices keep the details they were drafted with",
)
async def delete_contact(
    contact_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    contact = await _get(session, contact_id)
    await invoices.detach_contacts(session, [contact.id])
    await session.delete(contact)
    await session.commit()
    log.info("User %d deleted billing contact %d", current_user.id, contact_id)
