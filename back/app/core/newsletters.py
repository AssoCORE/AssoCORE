"""Newsletter writing and sending (F5, part 2). Consent, subscribers and
unsubscribe links are part 1, in `core/newsletter.py`.

Writers (`NEWSLETTER_WRITERS`) draft, upload images, preview and test;
senders (`NEWSLETTER_SENDERS`) send now, schedule and cancel.

Rendering: the Markdown (`body_md`, plain CommonMark, no raw HTML) goes
through markdown-it-py, is sanitised again with nh3 (an allow-list; links only
to http(s) and mailto, images only the newsletter's own `asset:<id>`), gets
inline styles and is wrapped in one Jinja2 template. A plain-text part comes
from the Markdown. Nothing remote is in the mail and nothing tracks it: images
travel as inline `cid:` parts.

Sending: recipients are resolved when sending starts (members who opted in and
hold a current membership, opted-in registrants of the chosen events, active
external subscribers), de-duplicated by email, and written as
`newsletter_deliveries`. The worker sends them `NEWSLETTER_RATE_PER_MIN` a
minute over one SMTP connection per batch. Every mail carries its recipient's
unsubscribe link and the RFC 8058 one-click headers.
"""

import asyncio
import base64
import logging
import os
import posixpath
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Any

import jinja2
import nh3
from markdown_it import MarkdownIt
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_files, mail
from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.images import InvalidImage, reencode
from app.core.newsletter import (
    unsubscribe_headers,
    unsubscribe_page_url,
    unsubscribe_token,
)
from app.core.worker import poller, utcnow
from app.db.models import (
    Membership,
    Newsletter,
    NewsletterConsent,
    NewsletterDelivery,
    NewsletterImage,
    NewsletterSubscriber,
    Post,
    User,
    event_registrations,
)

log = logging.getLogger(__name__)

NEWSLETTER_RATE_PER_MIN = int(os.getenv("NEWSLETTER_RATE_PER_MIN", "60"))
NEWSLETTER_IMAGE_MAX_BYTES = int(os.getenv("NEWSLETTER_IMAGE_MAX_BYTES", str(1024 * 1024)))
NEWSLETTER_MAX_EMAIL_BYTES = int(
    os.getenv("NEWSLETTER_MAX_EMAIL_BYTES", str(5 * 1024 * 1024))
)
IMAGE_RAW_MAX_BYTES = 20 * 1024 * 1024
MAX_ATTEMPTS = 3
# How long a batch holds its rows; far above any batch's sending time.
LEASE = timedelta(minutes=15)
# How long sending waits after the mail relay couldn't be reached.
OUTAGE_BACKOFF = timedelta(minutes=5)
FOLDER = f"{app_files.ROOT}/Newsletters"
TEMPLATES = Path(__file__).resolve().parent.parent / "templates" / "newsletter"
EDITABLE = ("draft", "scheduled", "canceled")
DONE = ("sent", "failed")


class NewsletterError(ValueError):
    """Refused by the rules (422)."""


class NewsletterConflict(NewsletterError):
    """The newsletter's state doesn't allow it (409)."""


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

_md = MarkdownIt("commonmark", {"html": False})
_ASSET = re.compile(r"^asset:(\d+)$")
_TAGS = {
    "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "code",
    "pre", "blockquote", "ul", "ol", "li", "a", "img",
}  # fmt: skip
# Inline styles: mail clients ignore most <style> blocks.
_STYLES = {
    "h1": "font-size:24px;margin:24px 0 12px;",
    "h2": "font-size:20px;margin:20px 0 10px;",
    "h3": "font-size:17px;margin:16px 0 8px;",
    "p": "margin:0 0 14px;line-height:1.5;",
    "a": "color:#2457c5;",
    "img": "max-width:100%;height:auto;border:0;",
    "blockquote": "margin:0 0 14px;padding-left:12px;border-left:3px solid #ccc;color:#555;",
    "pre": "background:#f4f4f4;padding:8px;overflow:auto;",
}


def _filter(tag: str, attr: str, value: str) -> str | None:
    if tag == "img" and attr == "src":
        return value if _ASSET.match(value) else None  # nothing remote
    if tag == "a" and attr == "href":
        return value if value.startswith(("http://", "https://", "mailto:")) else None
    return value


def _sanitise(html: str) -> str:
    clean = nh3.clean(
        html,
        tags=_TAGS,
        attributes={"a": {"href", "title"}, "img": {"src", "alt", "title"}},
        attribute_filter=_filter,
        url_schemes={"http", "https", "mailto", "asset"},
        link_rel="noopener noreferrer",
    )
    # An image left without a source (it was remote) goes entirely.
    clean = re.sub(r"<img(?![^>]*\ssrc=)[^>]*>", "", clean)
    for tag, style in _STYLES.items():
        clean = re.sub(rf"<{tag}(?=[\s>])", f'<{tag} style="{style}"', clean)
    return clean


def asset_ids(body_md: str) -> list[int]:
    """The images the body uses, in order, once each."""
    seen: list[int] = []
    for token in _md.parse(body_md or ""):
        for child in token.children or ():
            if child.type == "image":
                m = _ASSET.match(child.attrs.get("src", ""))
                if m and int(m.group(1)) not in seen:
                    seen.append(int(m.group(1)))
    return seen


def body_html(body_md: str, src_for: dict[int, str]) -> str:
    """The body as safe HTML, each `asset:<id>` replaced by `src_for[id]`
    (a `cid:` or a data URI); unknown assets are dropped."""
    html = _sanitise(_md.render(body_md or ""))

    def swap(m: re.Match) -> str:
        src = src_for.get(int(m.group(1)))
        return f'src="{src}"' if src else 'src=""'

    html = re.sub(r'src="asset:(\d+)"', swap, html)
    return re.sub(r'<img[^>]*\ssrc=""[^>]*>', "", html)


def body_text(body_md: str) -> str:
    """The plain-text part: the Markdown itself, readable as is, images named."""
    return re.sub(
        r"!\[([^\]]*)\]\(asset:\d+[^)]*\)",
        lambda m: f"[Image : {m.group(1)}]" if m.group(1) else "[Image]",
        body_md or "",
    )


_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(TEMPLATES), autoescape=True, undefined=jinja2.StrictUndefined
)


def wrap(subject: str, html: str, association: str, unsubscribe_url: str | None) -> str:
    return _env.get_template("email.html").render(
        subject=subject,
        body=jinja2.utils.markupsafe.Markup(html),
        association=association,
        unsubscribe_url=unsubscribe_url,
    )


async def _association_name(session: AsyncSession) -> str:
    from app.core.settings import load_settings

    return (await load_settings(session)).association_name or mail.MAIL_FROM_NAME


@dataclass(frozen=True)
class Asset:
    id: int
    data: bytes
    content_type: str
    cid: str  # without the angle brackets


async def load_assets(session: AsyncSession, n: Newsletter) -> list[Asset]:
    """The newsletter's images its body uses, read from storage."""
    ids = asset_ids(n.body_md)
    if not ids:
        return []
    rows = {
        img.id: img
        for img in (
            await session.execute(
                select(NewsletterImage).where(
                    NewsletterImage.newsletter_id == n.id, NewsletterImage.id.in_(ids)
                )
            )
        ).scalars()
    }
    assets = []
    for i in ids:
        img = rows.get(i)
        if img is None:
            continue
        data = await app_files.get(img.nc_path)
        assets.append(
            Asset(img.id, data, img.content_type, make_msgid(f"img{img.id}")[1:-1])
        )
    return assets


def _data_uri(a: Asset) -> str:
    return f"data:{a.content_type};base64,{base64.b64encode(a.data).decode()}"


async def web_html(session: AsyncSession, n: Newsletter) -> str:
    """The newsletter as a self-contained page (images inlined as data URIs),
    for the editor's preview and the in-app read view. No unsubscribe link."""
    assets = await load_assets(session, n)
    html = body_html(n.body_md, {a.id: _data_uri(a) for a in assets})
    return wrap(n.subject, html, await _association_name(session), None)


def build_message(
    n: Newsletter,
    assets: list[Asset],
    association: str,
    to: str,
    token: str,
    *,
    subject_prefix: str = "",
) -> EmailMessage:
    """One recipient's mail: text and HTML alternatives, the images as related
    inline parts, the unsubscribe link and one-click headers."""
    unsubscribe_url = unsubscribe_page_url(token)
    msg = mail.new_message(to, f"{subject_prefix}{n.subject}")
    for name, value in unsubscribe_headers(token).items():
        msg[name] = value
    text = body_text(n.body_md) + (
        f"\n\n--\n{association}\nSe désinscrire : {unsubscribe_url}\n"
    )
    msg.set_content(text)
    html = wrap(
        n.subject,
        body_html(n.body_md, {a.id: f"cid:{a.cid}" for a in assets}),
        association,
        unsubscribe_url,
    )
    msg.add_alternative(html, subtype="html")
    html_part = msg.get_payload()[1]
    for a in assets:
        maintype, _, subtype = a.content_type.partition("/")
        html_part.add_related(a.data, maintype, subtype, cid=f"<{a.cid}>")
    return msg


async def check_size(session: AsyncSession, n: Newsletter) -> None:
    """Refuse (NewsletterError) a mail above NEWSLETTER_MAX_EMAIL_BYTES."""
    assets = await load_assets(session, n)
    size = len(
        build_message(
            n, assets, await _association_name(session), "size@example.org", "s.0.x"
        ).as_bytes()
    )
    if size > NEWSLETTER_MAX_EMAIL_BYTES:
        raise NewsletterError(
            f"This newsletter makes a {size // 1024} KB email, over the "
            f"{NEWSLETTER_MAX_EMAIL_BYTES // 1024} KB limit: use fewer or smaller images"
        )


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


async def add_image(
    session: AsyncSession, n: Newsletter, raw: bytes, filename: str
) -> NewsletterImage:
    """Re-encode (no metadata, JPEG/PNG for mail clients), store and record an
    image. No commit. Raises NewsletterError, or storage's own error."""
    if n.status not in EDITABLE:
        raise NewsletterConflict("A newsletter being sent or sent can't change")
    if len(raw) > IMAGE_RAW_MAX_BYTES:
        raise NewsletterError("Image too large")
    try:
        image = await asyncio.to_thread(
            reencode, raw, NEWSLETTER_IMAGE_MAX_BYTES, mail_safe=True
        )
    except InvalidImage as e:
        raise NewsletterError(str(e))
    stem = posixpath.splitext(posixpath.basename(filename.replace("\\", "/")))[0]
    path = f"{FOLDER}/{n.id}/{uuid.uuid4().hex}.{image.extension}"
    await app_files.put(path, image.data)
    row = NewsletterImage(
        newsletter_id=n.id,
        filename=f"{(stem.strip() or 'image')[:200]}.{image.extension}",
        content_type=image.content_type,
        size=len(image.data),
        nc_path=path,
    )
    session.add(row)
    return row


async def remove_files(paths: list[str]) -> None:
    for path in paths:
        try:
            await app_files.remove(path)
        except Exception:
            log.warning("Could not remove a newsletter image", exc_info=True)


async def delete_newsletter(session: AsyncSession, n: Newsletter) -> list[str]:
    """Delete an unsent newsletter with its images. No commit. Returns the files
    to remove once committed."""
    if n.status not in EDITABLE:
        raise NewsletterConflict("Only a newsletter never sent can be deleted")
    paths = list(
        (
            await session.execute(
                select(NewsletterImage.nc_path).where(NewsletterImage.newsletter_id == n.id)
            )
        ).scalars()
    )
    await session.execute(delete(NewsletterImage).where(NewsletterImage.newsletter_id == n.id))
    await session.delete(n)
    return paths


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


def edit(n: Newsletter) -> None:
    """Editing a scheduled or canceled newsletter returns it to draft."""
    if n.status not in EDITABLE:
        raise NewsletterConflict("A newsletter being sent or sent can't change")
    n.status, n.scheduled_at, n.updated_at = "draft", None, utcnow()


def _empty_audience(a: dict) -> bool:
    return not (a.get("members") or a.get("event_ids") or a.get("external"))


async def schedule(
    session: AsyncSession, n: Newsletter, at: datetime, by: int
) -> None:
    """Schedule a draft (`at` now or later). No commit."""
    if n.status not in ("draft", "scheduled", "canceled"):
        raise NewsletterConflict(f"A {n.status} newsletter can't be scheduled")
    if not n.subject.strip() or not (n.body_md or "").strip():
        raise NewsletterError("A newsletter needs a subject and a body")
    if _empty_audience(n.audience):
        raise NewsletterError("Choose at least one audience")
    await check_size(session, n)
    n.status, n.scheduled_at, n.sent_by = "scheduled", at, by


def cancel(n: Newsletter) -> None:
    if n.status != "scheduled":
        raise NewsletterConflict("Only a scheduled newsletter can be canceled")
    n.status = "canceled"


def _opted_in_users():
    """User IDs whose latest consent row is an opt-in (the log is append-only,
    so the highest ID is the latest)."""
    latest = (
        select(func.max(NewsletterConsent.id))
        .where(NewsletterConsent.user_id.is_not(None))
        .group_by(NewsletterConsent.user_id)
    )
    return select(NewsletterConsent.user_id).where(
        NewsletterConsent.id.in_(latest), NewsletterConsent.action == "opt_in"
    )


@dataclass(frozen=True)
class Recipient:
    email: str
    user_id: int | None = None
    subscriber_id: int | None = None


async def resolve_recipients(session: AsyncSession, audience: dict) -> list[Recipient]:
    """Who gets it, now: de-duplicated by lower-cased email, members first."""
    opted_in = _opted_in_users()
    found: dict[str, Recipient] = {}

    def add(r: Recipient) -> None:
        found.setdefault(r.email.lower(), r)

    if audience.get("members"):
        today = utcnow().date()
        current = select(Membership.user_id).where(
            Membership.valid_from <= today, Membership.valid_until >= today
        )
        rows = await session.execute(
            select(User.id, User.mail).where(User.id.in_(opted_in), User.id.in_(current))
        )
        for uid, email in rows.all():
            add(Recipient(email, user_id=uid))
    if audience.get("event_ids"):
        rows = await session.execute(
            select(User.id, User.mail)
            .join(event_registrations, event_registrations.c.user_id == User.id)
            .where(
                event_registrations.c.event_id.in_(audience["event_ids"]),
                User.id.in_(opted_in),
            )
        )
        for uid, email in rows.all():
            add(Recipient(email, user_id=uid))
    if audience.get("external"):
        rows = await session.execute(
            select(NewsletterSubscriber.id, NewsletterSubscriber.email).where(
                NewsletterSubscriber.status == "active"
            )
        )
        for sid, email in rows.all():
            add(Recipient(email, subscriber_id=sid))
    return list(found.values())


async def start(session: AsyncSession, n: Newsletter) -> int:
    """Resolve the recipients and queue one delivery each. No commit. Returns
    how many. A newsletter nobody can receive is sent at once, to no one."""
    recipients = await resolve_recipients(session, n.audience)
    for r in recipients:
        session.add(
            NewsletterDelivery(
                newsletter_id=n.id,
                user_id=r.user_id,
                subscriber_id=r.subscriber_id,
                email=r.email,
            )
        )
    now = utcnow()
    n.status, n.started_at, n.recipients_count = "sending", now, len(recipients)
    log.info("Newsletter %d started for %d recipients", n.id, len(recipients))
    if not recipients:
        await _finish(session, n)
    return len(recipients)


async def start_due(session: AsyncSession, now: datetime | None = None) -> int:
    ids = list(
        (
            await session.execute(
                select(Newsletter.id).where(
                    Newsletter.status == "scheduled",
                    Newsletter.scheduled_at <= (now or utcnow()),
                )
            )
        ).scalars()
    )
    started = 0
    for nid in ids:
        # Locked, re-checked: another replica may have started it.
        n = await session.scalar(
            select(Newsletter)
            .where(Newsletter.id == nid, Newsletter.status == "scheduled")
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if n is None:
            continue
        await start(session, n)
        await session.commit()
        started += 1
    return started


async def _finish(session: AsyncSession, n: Newsletter) -> None:
    counts = dict(
        (
            await session.execute(
                select(NewsletterDelivery.status, func.count())
                .where(NewsletterDelivery.newsletter_id == n.id)
                .group_by(NewsletterDelivery.status)
            )
        ).all()
    )
    n.sent_count, n.failed_count = counts.get("sent", 0), counts.get("failed", 0)
    n.status = "failed" if n.failed_count and not n.sent_count else "sent"
    n.finished_at = utcnow()
    if n.audience.get("members") and n.sent_count:
        # The feed card opens the in-app read view.
        session.add(Post(kind="newsletter", newsletter_id=n.id, author_id=n.sent_by))
    log.info(
        "Newsletter %d %s: %d sent, %d failed", n.id, n.status, n.sent_count, n.failed_count
    )


def _token(d: NewsletterDelivery) -> str:
    if d.user_id is not None:
        return unsubscribe_token(user_id=d.user_id)
    return unsubscribe_token(subscriber_id=d.subscriber_id or 0)


async def send_batch(session: AsyncSession, now: datetime | None = None) -> int:
    """Send the next batch of the oldest newsletter being sent. Returns how
    many deliveries it handled.

    NEWSLETTER_RATE_PER_MIN is shared by every newsletter and replica: it counts
    the deliveries tried in the last minute. Each batch claims its rows with a
    lease (`locked_until`), so another replica's worker skips them even when
    sending takes longer than a minute; a lease that runs out (a crash) makes
    them pending again. Results are written by row ID, so a row deleted
    meanwhile (an opt-out, an erasure) is simply gone."""
    now = now or utcnow()
    tried = await session.scalar(
        select(func.count())
        .select_from(NewsletterDelivery)
        .where(NewsletterDelivery.last_attempt_at > now - timedelta(minutes=1))
    )
    budget = NEWSLETTER_RATE_PER_MIN - (tried or 0)
    if budget <= 0:
        return 0
    n = await session.scalar(
        select(Newsletter)
        .where(
            Newsletter.status == "sending",
            or_(Newsletter.next_batch_at.is_(None), Newsletter.next_batch_at <= now),
        )
        .order_by(Newsletter.started_at, Newsletter.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if n is None:
        return 0
    pending = (NewsletterDelivery.newsletter_id == n.id, NewsletterDelivery.status == "pending")
    batch = list(
        (
            await session.execute(
                select(NewsletterDelivery)
                .where(
                    *pending,
                    or_(
                        NewsletterDelivery.locked_until.is_(None),
                        NewsletterDelivery.locked_until < now,
                    ),
                )
                .order_by(NewsletterDelivery.id)
                .limit(budget)
                .with_for_update(skip_locked=True)
            )
        ).scalars()
    )
    if not batch:
        if await session.scalar(select(NewsletterDelivery.id).where(*pending).limit(1)) is None:
            await _finish(session, n)
        await session.commit()
        return 0
    for d in batch:
        d.attempts += 1
        d.locked_until, d.last_attempt_at = now + LEASE, now
    claimed = [(d.id, d.attempts, d.email, _token(d)) for d in batch]
    await session.commit()  # claimed: the slow part runs without a lock

    assets = await load_assets(session, n)
    association = await _association_name(session)
    messages = [build_message(n, assets, association, to, token) for _, _, to, token in claimed]
    results = await mail.send_batch(messages, purpose="newsletter")

    if all(e is not None and e.startswith(mail.NOT_TRIED) for e in results):
        # The relay is unreachable: nobody's attempt counts, and the next batch waits.
        await session.execute(
            update(NewsletterDelivery)
            .where(NewsletterDelivery.id.in_([c[0] for c in claimed]))
            .values(attempts=NewsletterDelivery.attempts - 1, locked_until=None)
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            update(Newsletter)
            .where(Newsletter.id == n.id)
            .values(next_batch_at=utcnow() + OUTAGE_BACKOFF)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        log.warning("Newsletter %d: mail relay unreachable, retrying later", n.id)
        return len(batch)

    sent_at = utcnow()
    for (did, attempts, _, _), error in zip(claimed, results):
        if error is None:
            values = {"status": "sent", "sent_at": sent_at, "error": None}
        elif error.startswith(mail.NOT_TRIED):
            values = {"attempts": attempts - 1}
        else:
            values = {
                "error": error[:100],
                "status": "failed" if attempts >= MAX_ATTEMPTS else "pending",
            }
        await session.execute(
            update(NewsletterDelivery)
            .where(NewsletterDelivery.id == did, NewsletterDelivery.status == "pending")
            .values(locked_until=None, **values)
            .execution_options(synchronize_session=False)
        )
    await session.commit()
    return len(batch)


@poller("newsletters")
async def _send(session: AsyncSession) -> int:
    started = await start_due(session)
    return started + await send_batch(session)


async def send_test(session: AsyncSession, n: Newsletter, user: User) -> bool:
    """The newsletter to its writer, as a recipient would get it."""
    msg = build_message(
        n,
        await load_assets(session, n),
        await _association_name(session),
        user.mail,
        unsubscribe_token(user_id=user.id),
        subject_prefix="[Test] ",
    )
    (error,) = await mail.send_batch([msg], purpose="newsletter test")
    return error is None


# ---------------------------------------------------------------------------
# Retention, export, erasure
# ---------------------------------------------------------------------------


async def purge_deliveries(session: AsyncSession, months: int, now=None) -> int:
    """Delivery rows of finished newsletters, `months` after they were created.
    The newsletter keeps its counts."""
    cutoff = (now or utcnow()) - timedelta(days=30 * months)
    result = await session.execute(
        delete(NewsletterDelivery).where(
            NewsletterDelivery.created_at < cutoff,
            NewsletterDelivery.newsletter_id.in_(
                select(Newsletter.id).where(Newsletter.status.in_(DONE))
            ),
        )
    )
    await session.commit()
    return result.rowcount or 0


@poller("purge_newsletter_deliveries", every=timedelta(days=1))
async def _purge_daily(session: AsyncSession) -> int:
    from app.core.settings import load_settings

    s = await load_settings(session)
    return await purge_deliveries(session, s.newsletter_delivery_retention_months)


@export_section("newsletters_received")
async def _export(session: AsyncSession, user) -> list[dict]:
    rows = await session.execute(
        select(Newsletter.subject, NewsletterDelivery.sent_at)
        .join(Newsletter, Newsletter.id == NewsletterDelivery.newsletter_id)
        .where(NewsletterDelivery.user_id == user.id, NewsletterDelivery.status == "sent")
        .order_by(NewsletterDelivery.sent_at)
    )
    return [{"subject": s, "sent_at": at.isoformat()} for s, at in rows.all()]


@erasure_step("newsletters")
async def _erase(session: AsyncSession, user) -> None:
    """Their deliveries go; newsletters they wrote or sent stay, without them."""
    await session.execute(
        delete(NewsletterDelivery).where(NewsletterDelivery.user_id == user.id)
    )
    await session.execute(
        update(Newsletter).where(Newsletter.author_id == user.id).values(author_id=None)
    )
    await session.execute(
        update(Newsletter).where(Newsletter.sent_by == user.id).values(sent_by=None)
    )


def stats(n: Newsletter) -> dict[str, Any]:
    return {
        "recipients_count": n.recipients_count,
        "sent_count": n.sent_count,
        "failed_count": n.failed_count,
    }

