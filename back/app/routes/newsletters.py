"""Writing and sending newsletters (F5, part 2): writers draft, add images,
preview and send themselves a test; senders send, schedule and cancel.

Paths use `{newsletter_id:int}` so `/newsletter/subscription` and
`/newsletter/subscribers` (other routers) never match them.
"""

import logging
from datetime import UTC

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files
from app.core import newsletters as rules
from app.core.dependencies import require_roles
from app.core.pagination import limit_param, offset_param, paginate
from app.core.roles import NEWSLETTER_SENDERS, NEWSLETTER_WRITERS
from app.core.worker import utcnow
from app.db import get_session
from app.db.models import Newsletter, NewsletterImage, User
from app.schemas.classes import Page
from app.schemas.newsletter import (
    NewsletterCreate,
    NewsletterImageOut,
    NewsletterOut,
    NewsletterStatus,
    NewsletterSummary,
    NewsletterUpdate,
    RenderedNewsletter,
    ScheduleRequest,
    SendTestResult,
)

log = logging.getLogger(__name__)

writer = require_roles(*NEWSLETTER_WRITERS)
sender = require_roles(*NEWSLETTER_SENDERS)
router = APIRouter(prefix="/newsletter", tags=["newsletter"], dependencies=[Depends(writer)])

ID = "/{newsletter_id:int}"


def _image_out(img: NewsletterImage) -> NewsletterImageOut:
    return NewsletterImageOut(
        id=img.id,
        filename=img.filename,
        content_type=img.content_type,
        size=img.size,
        markdown=f"![](asset:{img.id})",
    )


async def _out(session: AsyncSession, n: Newsletter) -> NewsletterOut:
    images = (
        await session.execute(
            select(NewsletterImage)
            .where(NewsletterImage.newsletter_id == n.id)
            .order_by(NewsletterImage.id)
        )
    ).scalars()
    out = NewsletterOut.model_validate(n)
    out.images = [_image_out(i) for i in images]
    return out


async def _get(session: AsyncSession, newsletter_id: int, *, lock: bool = False) -> Newsletter:
    stmt = select(Newsletter).where(Newsletter.id == newsletter_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    n = await session.scalar(stmt)
    if n is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Newsletter not found")
    return n


def _refused(e: rules.NewsletterError) -> HTTPException:
    code = (
        status.HTTP_409_CONFLICT
        if isinstance(e, rules.NewsletterConflict)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(code, detail=str(e))


@router.get("/", response_model=Page[NewsletterSummary], summary="List newsletters")
async def list_newsletters(
    status_: NewsletterStatus | None = Query(default=None, alias="status"),
    limit: int = limit_param(),
    offset: int = offset_param(),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Newsletter).order_by(Newsletter.created_at.desc(), Newsletter.id.desc())
    if status_:
        stmt = stmt.where(Newsletter.status == status_)
    return await paginate(session, stmt, limit, offset)


@router.post(
    "/", response_model=NewsletterOut, status_code=status.HTTP_201_CREATED, summary="Start a draft"
)
async def create_newsletter(
    body: NewsletterCreate,
    user: User = Depends(writer),
    session: AsyncSession = Depends(get_session),
):
    n = Newsletter(
        author_id=user.id,
        subject=body.subject,
        body_md=body.body_md,
        audience=body.audience.model_dump(),
        status="draft",
        created_at=utcnow(),
    )
    session.add(n)
    await session.commit()
    log.info("User %d created newsletter %d", user.id, n.id)
    return await _out(session, n)


@router.get(ID, response_model=NewsletterOut, summary="A newsletter, with its images")
async def get_newsletter(newsletter_id: int, session: AsyncSession = Depends(get_session)):
    return await _out(session, await _get(session, newsletter_id))


@router.put(
    ID,
    response_model=NewsletterOut,
    summary="Edit a newsletter not yet sent (a scheduled one returns to draft)",
)
async def update_newsletter(
    newsletter_id: int,
    body: NewsletterUpdate,
    session: AsyncSession = Depends(get_session),
):
    n = await _get(session, newsletter_id, lock=True)
    try:
        rules.edit(n)
    except rules.NewsletterError as e:
        raise _refused(e)
    if body.subject is not None:
        n.subject = body.subject
    if body.body_md is not None:
        n.body_md = body.body_md
    if body.audience is not None:
        n.audience = body.audience.model_dump()
    await session.commit()
    return await _out(session, n)


@router.delete(ID, status_code=status.HTTP_204_NO_CONTENT, summary="Delete an unsent newsletter")
async def delete_newsletter(
    newsletter_id: int,
    background: BackgroundTasks,
    user: User = Depends(writer),
    session: AsyncSession = Depends(get_session),
):
    n = await _get(session, newsletter_id, lock=True)
    try:
        paths = await rules.delete_newsletter(session, n)
    except rules.NewsletterError as e:
        raise _refused(e)
    await session.commit()
    background.add_task(rules.remove_files, paths)
    log.info("User %d deleted newsletter %d", user.id, newsletter_id)


# --- images ---


@router.post(
    ID + "/images",
    response_model=NewsletterImageOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add an image (re-encoded as JPEG or PNG, without metadata)",
)
async def upload_image(
    newsletter_id: int,
    file: UploadFile = File(...),
    user: User = Depends(writer),
    session: AsyncSession = Depends(get_session),
):
    n = await _get(session, newsletter_id)
    raw = await file.read(rules.IMAGE_RAW_MAX_BYTES + 1)
    try:
        img = await rules.add_image(session, n, raw, file.filename or "")
    except rules.NewsletterError as e:
        raise _refused(e)
    except Exception:
        log.warning("Could not store an image of newsletter %d", n.id, exc_info=True)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable")
    await session.commit()
    log.info("User %d added image %d to newsletter %d", user.id, img.id, n.id)
    return _image_out(img)


@router.get("/image/{image_id:int}", summary="An image of a newsletter, for the editor")
async def get_image(image_id: int, session: AsyncSession = Depends(get_session)):
    img = await session.get(NewsletterImage, image_id)
    if img is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Image not found")
    try:
        data = await app_files.get(img.nc_path)
    except Exception:
        log.warning("Could not read newsletter image %d", image_id, exc_info=True)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="File storage unavailable")
    return Response(
        content=data,
        media_type=img.content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


@router.delete(
    "/image/{image_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove an image from a newsletter not yet sent",
)
async def delete_image(
    image_id: int, background: BackgroundTasks, session: AsyncSession = Depends(get_session)
):
    img = await session.get(NewsletterImage, image_id)
    if img is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Image not found")
    n = await _get(session, img.newsletter_id, lock=True)
    if n.status not in rules.EDITABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="A newsletter being sent or sent can't change")
    path = img.nc_path
    await session.delete(img)
    await session.commit()
    background.add_task(rules.remove_files, [path])


# --- preview, test ---


@router.post(
    ID + "/preview",
    response_model=RenderedNewsletter,
    summary="The newsletter as recipients will see it, images inlined",
)
async def preview(newsletter_id: int, session: AsyncSession = Depends(get_session)):
    n = await _get(session, newsletter_id)
    return RenderedNewsletter(subject=n.subject, html=await rules.web_html(session, n))


@router.post(
    ID + "/test",
    response_model=SendTestResult,
    summary="Send the newsletter to yourself, subject prefixed with [Test]",
)
async def send_test(
    newsletter_id: int,
    user: User = Depends(writer),
    session: AsyncSession = Depends(get_session),
):
    n = await _get(session, newsletter_id)
    if not n.subject.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="A newsletter needs a subject")
    sent = await rules.send_test(session, n, user)
    log.info("User %d sent themselves a test of newsletter %d", user.id, n.id)
    return SendTestResult(sent=sent)


# --- sending (senders only) ---


@router.post(ID + "/schedule", response_model=NewsletterOut, summary="Schedule sending")
async def schedule(
    newsletter_id: int,
    body: ScheduleRequest,
    user: User = Depends(sender),
    session: AsyncSession = Depends(get_session),
):
    # Stored naive UTC, like every timestamp here.
    at = body.at.astimezone(UTC).replace(tzinfo=None) if body.at.tzinfo else body.at
    if at < utcnow():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Pick a time in the future")
    n = await _get(session, newsletter_id, lock=True)
    try:
        await rules.schedule(session, n, at, user.id)
    except rules.NewsletterError as e:
        raise _refused(e)
    await session.commit()
    log.info("User %d scheduled newsletter %d", user.id, n.id)
    return await _out(session, n)


@router.post(ID + "/send", response_model=NewsletterOut, summary="Send now")
async def send_now(
    newsletter_id: int,
    user: User = Depends(sender),
    session: AsyncSession = Depends(get_session),
):
    n = await _get(session, newsletter_id, lock=True)
    try:
        await rules.schedule(session, n, utcnow(), user.id)
    except rules.NewsletterError as e:
        raise _refused(e)
    await rules.start(session, n)
    await session.commit()
    log.info("User %d sent newsletter %d", user.id, n.id)
    return await _out(session, n)


@router.post(ID + "/cancel", response_model=NewsletterOut, summary="Cancel a scheduled sending")
async def cancel(
    newsletter_id: int,
    user: User = Depends(sender),
    session: AsyncSession = Depends(get_session),
):
    n = await _get(session, newsletter_id, lock=True)
    try:
        rules.cancel(n)
    except rules.NewsletterError as e:
        raise _refused(e)
    await session.commit()
    log.info("User %d canceled newsletter %d", user.id, n.id)
    return await _out(session, n)
