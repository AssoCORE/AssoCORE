"""Chat attachments (F6): downloads, after the membership check.

Stored-XSS rules: only png, jpeg, gif and webp (sniffed from the bytes at upload)
are served inline. Everything else, SVG and HTML included, is a download, with
`nosniff` and a sandboxing CSP so a browser never runs it as a page of ours.
"""

import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core import messaging as chat
from app.core.dependencies import get_current_user
from app.db.database import get_session
from app.db.models import Message, MessageAttachment, User
from app.routes.conversations import conversation_for

log = logging.getLogger(__name__)

router = APIRouter(prefix="/attachment", tags=["message"])


def _disposition(kind: str, filename: str) -> str:
    ascii_name = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\;' else "_"
        for c in filename
    )
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


@router.delete(
    "/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Discard a file I uploaded but haven't sent",
)
async def discard(
    attachment_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    a = await session.get(MessageAttachment, attachment_id)
    if a is None or a.uploaded_by != current_user.id or a.message_id is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Attachment not found")
    path = a.nc_path
    await session.delete(a)
    await session.commit()
    await chat.remove_files([path])


@router.get("/{attachment_id}", summary="Download an attachment")
async def download(
    attachment_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    not_found = HTTPException(status.HTTP_404_NOT_FOUND, detail="Attachment not found")
    a = await session.get(MessageAttachment, attachment_id)
    if a is None:
        raise not_found
    if a.message_id is None:
        # Not sent yet: only its uploader.
        if a.uploaded_by != current_user.id:
            raise not_found
    else:
        try:
            conv, _ = await conversation_for(session, a.conversation_id, current_user)
        except HTTPException:
            raise not_found
        message = await session.get(Message, a.message_id)
        if message.deleted_at is not None and not chat.sees_deleted(conv, current_user):
            raise not_found
    try:
        data = await app_files.get(a.nc_path)
    except Exception:
        log.warning("Could not read attachment %d", a.id, exc_info=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable"
        )
    inline = a.content_type in chat.INLINE_TYPES
    return Response(
        content=data,
        media_type=(
            a.content_type
            if inline or a.content_type == "application/pdf"
            else "application/octet-stream"
        ),
        headers={
            "Content-Disposition": _disposition(
                "inline" if inline else "attachment", a.filename
            ),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, max-age=3600",
        },
    )
