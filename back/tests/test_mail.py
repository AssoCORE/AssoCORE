"""`send_mail()` itself: what reaches the SMTP relay."""


async def test_attachments_go_out_with_the_message(monkeypatch):
    import aiosmtplib

    from app.core import mail

    sent = []

    async def _send(msg, **kwargs):
        sent.append(msg)

    monkeypatch.setattr(mail, "MAIL_ENABLED", True)
    monkeypatch.setattr(aiosmtplib, "send", _send)
    ok = await mail.send_mail(
        "alice@example.com",
        "Reçu R2026-0001",
        "Ci-joint votre reçu.",
        purpose="document",
        attachments=[mail.Attachment("R2026-0001.pdf", b"%PDF-1.7", "application/pdf")],
    )
    assert ok
    (msg,) = sent
    (part,) = list(msg.iter_attachments())
    assert part.get_filename() == "R2026-0001.pdf"
    assert part.get_content_type() == "application/pdf"
    assert part.get_content() == b"%PDF-1.7"
    assert "Ci-joint votre reçu." in msg.get_body(("plain",)).get_content()
