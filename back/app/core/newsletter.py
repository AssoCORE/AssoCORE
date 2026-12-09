"""Newsletter consent, external subscribers and unsubscribe links (F5, part 1).

Consent is opt-in only (GDPR art. 6(1)(a), 7). `newsletter_consents` is an
append-only log: a person's current status is their latest row, and each row
records which wording they saw (`NEWSLETTER_CONSENT_WORDING`). Members opt in at
invitation acceptance or in their profile; people without an account subscribe
with a double opt-in (a confirmation email). No IP is stored.

Every newsletter carries a per-recipient unsubscribe link: an HMAC with
`SECRET_KEY` over the recipient, which doesn't expire and is checked in
constant time.
"""

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure import erasure_step
from app.core.export import export_section
from app.core.mail import FRONTEND_URL, send_mail
from app.core.security import SECRET_KEY
from app.core.worker import poller, utcnow
from app.db.models import NewsletterConsent, NewsletterSubscriber

log = logging.getLogger(__name__)

# The text people agree to, by version. Never edit a published version: add one.
NEWSLETTER_CONSENT_WORDING = {
    1: (
        "Recevoir la newsletter de l'association par email. "
        "Vous pouvez vous désinscrire à tout moment, depuis votre profil ou le lien en bas de chaque newsletter."
    ),
}
CURRENT_WORDING = max(NEWSLETTER_CONSENT_WORDING)

CONFIRM_VALID = timedelta(hours=48)
PENDING_DAYS = 7

USER, SUBSCRIBER = "u", "s"


# --- consent ---


async def latest_consent(
    session: AsyncSession, *, user_id: int | None = None, subscriber_id: int | None = None
) -> NewsletterConsent | None:
    column = (
        NewsletterConsent.user_id if user_id is not None else NewsletterConsent.subscriber_id
    )
    return (
        await session.execute(
            select(NewsletterConsent)
            .where(column == (user_id if user_id is not None else subscriber_id))
            .order_by(NewsletterConsent.created_at.desc(), NewsletterConsent.id.desc())
            .limit(1)
        )
    ).scalars().first()


async def is_subscribed(session: AsyncSession, user_id: int) -> bool:
    latest = await latest_consent(session, user_id=user_id)
    return latest is not None and latest.action == "opt_in"


async def set_user_consent(
    session: AsyncSession, user_id: int, opt_in: bool, source: str
) -> bool:
    """Log a change of the user's consent, without committing. Returns whether
    it changed: setting the current status again writes nothing. Opting out
    also drops what a newsletter being sent still had to send them (art. 7(3))."""
    if await is_subscribed(session, user_id) == opt_in:
        return False
    if not opt_in:
        from app.db.models import NewsletterDelivery

        await session.execute(
            delete(NewsletterDelivery).where(
                NewsletterDelivery.user_id == user_id, NewsletterDelivery.status == "pending"
            )
        )
    session.add(
        NewsletterConsent(
            user_id=user_id,
            action="opt_in" if opt_in else "opt_out",
            wording_version=CURRENT_WORDING,
            source=source,
            created_at=utcnow(),
        )
    )
    return True


# --- external subscribers (double opt-in) ---


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def request_subscription(
    session: AsyncSession, email: str, name: str | None
) -> tuple[int, str] | None:
    """Create or refresh a pending subscriber, and commit. Returns the subscriber's
    ID and the confirmation token to email (`send_confirmation`), or None for an
    address already active, which gets nothing."""
    subscriber = (
        await session.execute(
            select(NewsletterSubscriber).where(NewsletterSubscriber.email == email)
        )
    ).scalars().first()
    if subscriber is not None and subscriber.status == "active":
        return None
    if subscriber is None:
        subscriber = NewsletterSubscriber(email=email, name=name, status="pending")
        session.add(subscriber)
    elif name:
        subscriber.name = name
    token = secrets.token_urlsafe(32)
    subscriber.confirm_token_hash = _hash(token)
    subscriber.confirm_sent_at = utcnow()
    await session.commit()
    return subscriber.id, token


async def send_confirmation(subscriber_id: int, email: str, token: str) -> None:
    """Email the double opt-in link. Runs after the 202 (`BackgroundTasks`)."""
    link = f"{FRONTEND_URL}/newsletter/confirm?token={token}"
    body = (
        "Hello,\n\n"
        "Someone, hopefully you, asked to receive the association's newsletter at this address.\n\n"
        f"Confirm with the link below (valid for {int(CONFIRM_VALID.total_seconds() // 3600)} hours):\n"
        f"{link}\n\n"
        "If it wasn't you, ignore this email: nothing will be sent, and the address is deleted "
        f"within {PENDING_DAYS} days.\n\n"
        "— AssoCORE"
    )
    sent = await send_mail(
        to=email, subject="Confirm your newsletter subscription", body=body,
        purpose="newsletter confirmation",
    )
    if not sent:
        log.error("Newsletter confirmation for subscriber %d was not delivered", subscriber_id)


async def confirm_subscription(session: AsyncSession, token: str) -> NewsletterSubscriber | None:
    """Activate the subscriber behind `token` and log their consent. None if the
    token is unknown or older than 48 hours."""
    subscriber = (
        await session.execute(
            select(NewsletterSubscriber).where(
                NewsletterSubscriber.confirm_token_hash == _hash(token)
            )
        )
    ).scalars().first()
    if subscriber is None or subscriber.confirm_sent_at + CONFIRM_VALID < utcnow():
        return None
    now = utcnow()
    subscriber.status = "active"
    subscriber.confirmed_at = now
    subscriber.confirm_token_hash = None
    session.add(
        NewsletterConsent(
            subscriber_id=subscriber.id, action="opt_in", wording_version=CURRENT_WORDING,
            source="email_confirmation", created_at=now,
        )
    )
    await session.commit()
    log.info("Newsletter subscriber %d confirmed", subscriber.id)
    return subscriber


async def delete_subscriber(session: AsyncSession, subscriber_id: int) -> bool:
    """Delete an external subscriber and their consent log, and commit. Coming
    back requires a new double opt-in, so nothing needs to be remembered.
    Their newsletter deliveries go too."""
    from app.db.models import NewsletterDelivery

    await session.execute(
        delete(NewsletterDelivery).where(NewsletterDelivery.subscriber_id == subscriber_id)
    )
    await session.execute(
        delete(NewsletterConsent).where(NewsletterConsent.subscriber_id == subscriber_id)
    )
    result = await session.execute(
        delete(NewsletterSubscriber).where(NewsletterSubscriber.id == subscriber_id)
    )
    await session.commit()
    return bool(result.rowcount)


# --- unsubscribe links ---


def _signature(kind: str, recipient_id: int) -> str:
    message = f"newsletter-unsubscribe:{kind}:{recipient_id}".encode()
    return hmac.new(SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def unsubscribe_token(*, user_id: int | None = None, subscriber_id: int | None = None) -> str:
    kind, rid = (USER, user_id) if user_id is not None else (SUBSCRIBER, subscriber_id)
    return f"{kind}.{rid}.{_signature(kind, rid)}"


def parse_unsubscribe_token(token: str) -> tuple[str, int] | None:
    try:
        kind, rid, signature = token.split(".")
        recipient_id = int(rid)
    except ValueError:
        return None
    if kind not in (USER, SUBSCRIBER):
        return None
    if not hmac.compare_digest(signature, _signature(kind, recipient_id)):
        return None
    return kind, recipient_id


def unsubscribe_headers(token: str) -> dict[str, str]:
    """The RFC 8058 one-click headers every newsletter carries (part 2 sends them).

    The mail client POSTs to the frontend's server, which forwards to
    `POST /public/newsletter/unsubscribe`: the API itself isn't public."""
    return {
        "List-Unsubscribe": f"<{FRONTEND_URL}/api/newsletter/unsubscribe?token={token}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def unsubscribe_page_url(token: str) -> str:
    """The link in the mail's footer: the frontend page, which asks the API."""
    return f"{FRONTEND_URL}/newsletter/unsubscribe?token={token}"


async def unsubscribe(session: AsyncSession, token: str, source: str) -> bool:
    """Apply an unsubscribe link. False when the token is invalid. Repeating it,
    or using it after the person is gone, is fine."""
    parsed = parse_unsubscribe_token(token)
    if parsed is None:
        return False
    kind, recipient_id = parsed
    if kind == SUBSCRIBER:
        if await delete_subscriber(session, recipient_id):
            log.info("Newsletter subscriber %d unsubscribed", recipient_id)
        return True
    from app.db.models import User

    if await session.get(User, recipient_id) is not None:
        if await set_user_consent(session, recipient_id, False, source):
            await session.commit()
            log.info("User %d unsubscribed from the newsletter", recipient_id)
    return True


# --- retention, export, erasure ---


async def purge_pending_subscribers(session: AsyncSession, now: datetime | None = None) -> int:
    """Delete subscribers who never confirmed, `PENDING_DAYS` after the last link."""
    cutoff = (now or utcnow()) - timedelta(days=PENDING_DAYS)
    result = await session.execute(
        delete(NewsletterSubscriber).where(
            NewsletterSubscriber.status == "pending",
            NewsletterSubscriber.confirm_sent_at < cutoff,
        )
    )
    await session.commit()
    return result.rowcount or 0


@poller("purge_pending_subscribers", every=timedelta(days=1))
async def _purge_pending_daily(session: AsyncSession) -> int:
    return await purge_pending_subscribers(session)


@export_section("newsletter_consents")
async def _export_consents(session: AsyncSession, user) -> list[dict]:
    rows = (
        await session.execute(
            select(NewsletterConsent)
            .where(NewsletterConsent.user_id == user.id)
            .order_by(NewsletterConsent.created_at, NewsletterConsent.id)
        )
    ).scalars()
    return [
        {
            "action": c.action,
            "wording": NEWSLETTER_CONSENT_WORDING.get(c.wording_version),
            "wording_version": c.wording_version,
            "source": c.source,
            "created_at": c.created_at.isoformat(),
        }
        for c in rows
    ]


@erasure_step("newsletter_consents")
async def _erase_consents(session: AsyncSession, user) -> None:
    await session.execute(delete(NewsletterConsent).where(NewsletterConsent.user_id == user.id))
