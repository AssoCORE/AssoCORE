"""Integration tests: password-reset flow (forgot → email → reset → session killed)."""

import itertools
from unittest.mock import AsyncMock, patch

import pytest
from tests.helpers import register

_counter = itertools.count(1000)  # offset from test_auth.py counter


def _unique_user(prefix: str = "pwreset") -> dict:
    n = next(_counter)
    return {
        "name": "Reset",
        "firstname": "Test",
        "username": f"{prefix}_{n}",
        "password": "Test@1234!",
        "mail": f"{prefix}_{n}@example.com",
    }


async def _register(client, payload: dict) -> dict:
    resp = await register(client, payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _login(client, username: str, password: str) -> dict:
    resp = await client.post(
        "/user/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# Forgot
# ---------------------------------------------------------------------------


async def test_forgot_existing_address_returns_202(client):
    payload = _unique_user("forgot")
    await _register(client, payload)

    with patch("app.routes.user.send_mail", new_callable=AsyncMock, return_value=True):
        resp = await client.post(
            "/user/password/forgot", json={"mail": payload["mail"]}
        )
    assert resp.status_code == 202


async def test_forgot_unknown_address_still_returns_202(client):
    """Enumeration protection — must not distinguish known from unknown addresses."""
    resp = await client.post(
        "/user/password/forgot", json={"mail": "nobody_at_all@example.com"}
    )
    assert resp.status_code == 202


async def test_forgot_sends_email_with_reset_link(client):
    payload = _unique_user("link")
    await _register(client, payload)

    captured = {}

    async def _capture(to, subject, body, html=None, **_):
        captured["to"] = to
        captured["subject"] = subject
        captured["body"] = body
        return True

    with patch("app.routes.user.send_mail", side_effect=_capture):
        resp = await client.post(
            "/user/password/forgot", json={"mail": payload["mail"]}
        )
    assert resp.status_code == 202
    assert captured.get("to") == payload["mail"]
    assert "reset-password" in captured.get("body", "")
    assert "token=" in captured.get("body", "")


# ---------------------------------------------------------------------------
# Reset
# ---------------------------------------------------------------------------


async def _get_reset_token(client, mail: str) -> str:
    """Trigger forgot and capture the raw token from the emailed link."""
    token_holder = {}

    async def _capture(to, subject, body, html=None, **_):
        # Link: {FRONTEND_URL}/reset-password?token=<token>\n
        if "token=" in body:
            token_holder["token"] = body.split("token=")[1].split()[0].strip()
        return True

    with patch("app.routes.user.send_mail", side_effect=_capture):
        await client.post("/user/password/forgot", json={"mail": mail})

    return token_holder["token"]


async def test_reset_changes_password(client):
    payload = _unique_user("reset")
    await _register(client, payload)

    token = await _get_reset_token(client, payload["mail"])

    resp = await client.post(
        "/user/password/reset",
        json={"token": token, "password": "NewPass@9876!"},
    )
    assert resp.status_code == 204

    # Old password no longer works
    resp = await client.post(
        "/user/login",
        json={"username": payload["username"], "password": payload["password"]},
    )
    assert resp.status_code == 401

    # New password works
    resp = await client.post(
        "/user/login",
        json={"username": payload["username"], "password": "NewPass@9876!"},
    )
    assert resp.status_code == 200


async def test_reset_token_is_single_use(client):
    payload = _unique_user("once")
    await _register(client, payload)

    token = await _get_reset_token(client, payload["mail"])

    # First use succeeds
    r1 = await client.post(
        "/user/password/reset",
        json={"token": token, "password": "FirstNew@1!"},
    )
    assert r1.status_code == 204

    # Replay is rejected
    r2 = await client.post(
        "/user/password/reset",
        json={"token": token, "password": "SecondNew@2!"},
    )
    assert r2.status_code == 400


async def test_reset_invalid_token_returns_400(client):
    resp = await client.post(
        "/user/password/reset",
        json={"token": "this-token-was-never-issued", "password": "Valid@1234!"},
    )
    assert resp.status_code == 400


async def test_reset_kills_existing_sessions(client):
    """The security invariant: a reset must invalidate the attacker's tokens."""
    payload = _unique_user("killsess")
    await _register(client, payload)

    # Log in and obtain a refresh token
    tokens = await _login(client, payload["username"], payload["password"])

    token = await _get_reset_token(client, payload["mail"])

    resp = await client.post(
        "/user/password/reset",
        json={"token": token, "password": "AfterReset@1!"},
    )
    assert resp.status_code == 204

    # The pre-reset refresh token must now be dead
    resp = await client.post(
        "/user/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert resp.status_code == 401


async def test_reset_weak_password_rejected(client):
    payload = _unique_user("weakpw")
    await _register(client, payload)

    token = await _get_reset_token(client, payload["mail"])

    resp = await client.post(
        "/user/password/reset",
        json={"token": token, "password": "weak"},
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# What #173 had to fix before merging (#193)
# ---------------------------------------------------------------------------


async def test_forgot_does_its_work_after_the_response(db_session):
    """The token and the email run as a background task, so a known address
    takes no longer to answer than an unknown one (no timing enumeration)."""
    from fastapi import BackgroundTasks
    from starlette.requests import Request

    from app.routes.user import ForgotPasswordRequest, forgot_password
    from app.db.models import User

    user = User(
        name="T", firstname="Timing", username="timing_user", password="x",
        mail="timing_user@example.com",
    )
    db_session.add(user)
    await db_session.commit()

    tasks = BackgroundTasks()
    store = AsyncMock()
    request = Request({"type": "http", "headers": [], "client": ("1.2.3.4", 1)})
    with patch("app.routes.user.send_mail", new_callable=AsyncMock) as send:
        await forgot_password(
            request,
            ForgotPasswordRequest(mail="timing_user@example.com"),
            tasks,
            session=db_session,
            store=store,
        )
        # Nothing done yet: only queued.
        send.assert_not_awaited()
        store.store_pwreset.assert_not_awaited()
        assert len(tasks.tasks) == 1

        await tasks()  # what Starlette runs after sending the 202
        store.store_pwreset.assert_awaited_once()
        send.assert_awaited_once()


async def test_reset_email_states_the_configured_expiry(client):
    payload = _unique_user("expiry")
    await _register(client, payload)
    captured = {}

    async def _capture(to, subject, body, html=None, **_):
        captured["body"] = body
        return True

    with (
        patch("app.routes.user.PASSWORD_RESET_EXPIRE_MINUTES", 45),
        patch("app.routes.user.send_mail", side_effect=_capture),
    ):
        await client.post("/user/password/forgot", json={"mail": payload["mail"]})
    assert "valid for 45 minutes" in captured["body"]


async def test_failed_delivery_logs_the_user_id_not_the_address(client, caplog):
    payload = _unique_user("nolog")
    user = await _register(client, payload)

    with patch("app.routes.user.send_mail", new_callable=AsyncMock, return_value=False):
        resp = await client.post(
            "/user/password/forgot", json={"mail": payload["mail"]}
        )
    assert resp.status_code == 202
    assert f"user {user['id']}" in caplog.text
    assert payload["mail"] not in caplog.text
    assert payload["firstname"] not in caplog.text


async def test_send_mail_never_logs_the_message(caplog, monkeypatch):
    from app.core import mail

    caplog.set_level("INFO", logger="app.core.mail")
    monkeypatch.setattr(mail, "MAIL_ENABLED", False)
    assert await mail.send_mail(
        "alice@example.com", "Hello Alice", "secret body", purpose="password reset"
    ) is False

    # A transport failure whose message echoes the address (as an SMTP 550 does).
    monkeypatch.setattr(mail, "MAIL_ENABLED", True)

    async def _refuse(*args, **kwargs):
        raise OSError("550 alice@example.com: mailbox unavailable")

    import aiosmtplib

    monkeypatch.setattr(aiosmtplib, "send", _refuse)
    assert await mail.send_mail(
        "alice@example.com", "Hello Alice", "secret body", purpose="password reset"
    ) is False

    assert "password reset" in caplog.text
    for secret in ("alice@example.com", "Hello Alice", "secret body"):
        assert secret not in caplog.text


async def test_no_mail_when_the_token_cannot_be_stored(client, caplog):
    from app.core.tokens import RedisUnavailable

    payload = _unique_user("redisdown")
    user = await _register(client, payload)
    with (
        patch(
            "app.core.tokens.TokenStore.store_pwreset",
            new_callable=AsyncMock,
            side_effect=RedisUnavailable("down"),
        ),
        patch("app.routes.user.send_mail", new_callable=AsyncMock) as send,
    ):
        resp = await client.post(
            "/user/password/forgot", json={"mail": payload["mail"]}
        )
    assert resp.status_code == 202  # still: enumeration protection holds
    send.assert_not_awaited()
    assert f"user {user['id']}" in caplog.text
