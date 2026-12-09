"""`send_mail()` and `send_batch()` themselves: what reaches the SMTP relay."""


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


async def test_a_batch_shares_one_connection_and_reports_each(monkeypatch):
    import aiosmtplib

    from app.core import mail

    connections = []

    class FakeSMTP:
        def __init__(self, **kwargs):
            self.sent = []
            connections.append(self)

        async def connect(self):
            pass

        async def login(self, *args):
            pass

        async def send_message(self, msg):
            if msg["To"] == "bounce@example.com":
                raise aiosmtplib.SMTPRecipientsRefused([])
            self.sent.append(msg["To"])

        async def quit(self):
            pass

    monkeypatch.setattr(mail, "MAIL_ENABLED", True)
    monkeypatch.setattr(aiosmtplib, "SMTP", FakeSMTP)
    messages = [mail.new_message(to, "Lettre") for to in ("a@example.com", "bounce@example.com")]
    for m in messages:
        m.set_content("Bonjour")

    results = await mail.send_batch(messages, purpose="newsletter")

    assert results == [None, "SMTPRecipientsRefused"]
    (smtp,) = connections
    assert smtp.sent == ["a@example.com"]


async def test_a_batch_without_mail_sends_nothing(monkeypatch):
    from app.core import mail

    monkeypatch.setattr(mail, "MAIL_ENABLED", False)
    assert await mail.send_batch([mail.new_message("a@example.com", "x")], purpose="newsletter") == [
        "MailDisabled"
    ]


async def test_an_unreachable_relay_tries_nothing(monkeypatch):
    import aiosmtplib

    from app.core import mail

    class Down:
        def __init__(self, **kwargs):
            pass

        async def connect(self):
            raise aiosmtplib.SMTPConnectError("down")

    monkeypatch.setattr(mail, "MAIL_ENABLED", True)
    monkeypatch.setattr(aiosmtplib, "SMTP", Down)
    results = await mail.send_batch(
        [mail.new_message("a@example.com", "x"), mail.new_message("b@example.com", "x")],
        purpose="newsletter",
    )
    assert results == [mail.NOT_TRIED + "SMTPConnectError"] * 2
