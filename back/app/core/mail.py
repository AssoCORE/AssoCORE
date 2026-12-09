"""Async email delivery.

`send_mail()` is the single outbound path for all email in AssoCORE.

Behaviour when MAIL_ENABLED=false: logs at INFO and returns False without
connecting — safe on a bare dev box with no SMTP anywhere.

Logs never contain the recipient, the subject or the body: they are personal
data. Callers pass a `purpose` ("password reset", ...) and log their own IDs.

Behaviour on transport failure: logs at ERROR and returns False. The caller
decides whether that matters; a courtesy side-effect (event confirmation) should
swallow it; a password-reset that silently fails leaves the user stuck — see the
forgot-password endpoint for how to surface that correctly without breaking
enumeration safety.
"""

import logging
import os
from dataclasses import dataclass
from email.message import EmailMessage

log = logging.getLogger(__name__)

MAIL_ENABLED = os.getenv("MAIL_ENABLED", "false").lower() in ("1", "true", "yes")
SMTP_HOST = os.getenv("SMTP_HOST", "mailpit")
SMTP_PORT = int(os.getenv("SMTP_PORT", "1025"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "false").lower() in ("1", "true", "yes")
MAIL_FROM = os.getenv("MAIL_FROM", "no-reply@assocore.local")
MAIL_FROM_NAME = os.getenv("MAIL_FROM_NAME", "AssoCORE")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")


@dataclass(frozen=True)
class Attachment:
    filename: str
    data: bytes
    content_type: str = "application/octet-stream"


async def send_mail(
    to: str,
    subject: str,
    body: str,
    html: str | None = None,
    *,
    purpose: str = "mail",
    attachments: list[Attachment] | None = None,
) -> bool:
    """Send an email. Returns True on success, False otherwise. Never raises.

    `purpose` is the only thing logged about the message.
    """
    if not MAIL_ENABLED:
        log.info("MAIL_ENABLED=false: %s not sent", purpose)
        return False

    msg = EmailMessage()
    msg["From"] = f"{MAIL_FROM_NAME} <{MAIL_FROM}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    for a in attachments or ():
        maintype, _, subtype = a.content_type.partition("/")
        msg.add_attachment(
            a.data, maintype=maintype, subtype=subtype or "octet-stream", filename=a.filename
        )

    try:
        import aiosmtplib

        await aiosmtplib.send(
            msg,
            hostname=SMTP_HOST,
            port=SMTP_PORT,
            username=SMTP_USER or None,
            password=SMTP_PASSWORD or None,
            start_tls=SMTP_STARTTLS,
        )
        return True
    except Exception as exc:
        # exc_info carries the exception, whose text can name the recipient (an
        # SMTP 550 echoes the address): log its type only.
        log.error("Failed to send %s (%s)", purpose, type(exc).__name__)
        return False
